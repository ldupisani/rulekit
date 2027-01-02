"""Conservative recommendations for test order, never permission to skip a gate."""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile

from ..data.project import load_project
from ..data.packs import PackError
from ..data.registry import CompileError
from ..generation.ask_coverage import AskCoverage
from ..lint.blast_radius import category_references
from .runner import ROOT, git


def resolve_base(base, root=ROOT):
    return git("rev-parse", "--verify", "--end-of-options", base + "^{commit}", root=root).decode().strip()


def export_base(commit, destination, root=ROOT):
    """Only source and manifests. Never export or copy local datasets."""
    with tempfile.TemporaryFile() as archive:
        subprocess.run(["git", "archive", commit, "src", "packs", "projects/curated",
                        "projects/gsm8k/project.yaml"], check=True, stdout=archive, cwd=root)
        archive.seek(0)
        with tarfile.open(fileobj=archive) as tree:
            tree.extractall(destination, filter="data")


def _runtime(value):
    if isinstance(value, dict):
        return {k: _runtime(v) for k, v in value.items()
                if k != "generation" and not k.startswith("generation_")}
    if isinstance(value, (list, tuple)):
        return [_runtime(v) for v in value]
    return value


def _changed(old, new):
    return {k for k in old.keys() | new.keys() if old.get(k) != new.get(k)}


def _links(project):
    links = defaultdict(set)
    for group in AskCoverage.read(project.root).targets.values():
        for rule, targets in group.items():
            for target in targets:
                links[rule].add(target.ask)
                links[target.ask].add(rule)
    for ask in project.registry.ask_forms:
        if plan := ask.generation.scenario:
            for step in plan.steps:
                if step.rule:
                    links[step.rule].add(ask.id)
                    links[ask.id].add(step.rule)
    return links


def _relations(project):
    reg = project.registry
    edges = defaultdict(set)
    for rule in (*reg.rules, *reg.ask_forms):
        for cat in category_references(rule, reg.category_parents, reg.grammatical_roles):
            edges["category", cat].add(rule.id)
        for fact in getattr(rule, "emits", ()):
            edges["fact", fact.fact].add(rule.id)
        for reading in (rule, *getattr(rule, "interpretations", ())):
            consumer = getattr(reading, "resolves", {}).get("consumer")
            if isinstance(consumer, str):
                edges["consumer", consumer].add(rule.id)
    if reg.notation:
        for production in reg.notation.productions():
            for _, cat in reg.notation.category_roles(production):
                edges["category", cat].add(production.rule_id)
    return edges


def analyse(old, new):
    # Match by compiled ID, across both states. A removal can expose a
    # different reader, and a new rule may never occur in a historical trace.
    def rules(project):
        return {rule.id: rule.model_dump(exclude_none=True, warnings=False)
                for rule in (*project.registry.rules, *project.registry.asks)}

    before, after = rules(old), rules(new)
    changed = _changed(before, after)
    generation = {k for k in changed if _runtime(before.get(k)) == _runtime(after.get(k))}
    categories, words = set(), set()
    for field in ("category_members", "category_parents", "category_includes",
                  "attribute_compatibility", "partitive_measure_compatibility"):
        categories.update(_changed(getattr(old.registry, field), getattr(new.registry, field)))
    for field in ("lexicon", "plural_to_singular", "verb_lemmas", "_surface_categories"):
        words.update(_changed(getattr(old.registry, field), getattr(new.registry, field)))
    affected = set(changed)
    # Include morphologically linked surfaces and parents of included sets.
    for project in (old, new):
        reg = project.registry
        for forms in (reg.plural_to_singular, reg.verb_lemmas):
            words.update(forms[w] for w in words.copy() if w in forms)
            words.update(w for w, lemma in forms.items() if lemma in words)
    for field in ("property_aliases", "context_synonyms"):
        for key in _changed(getattr(old.registry, field), getattr(new.registry, field)):
            words.add(key)
            for reg in (old.registry, new.registry):
                value = getattr(reg, field).get(key)
                if isinstance(value, str):
                    words.add(value)
                elif value:
                    categories.add(value[0])
                    words.update(value[1])
    links, edges = defaultdict(set), defaultdict(set)
    prior, current = _links(old), _links(new)
    for project, targets in ((old, prior), (new, current)):
        reg = project.registry
        for w in words:
            categories.update(reg._surface_categories.get(w, ()))
        for category in tuple(categories):
            categories.update(reg.cat_ancestors(category))
        for key, values in targets.items():
            links[key].update(values)
        for key, values in _relations(project).items():
            edges[key].update(values)
    for category in categories:
        affected.update(edges["category", category])
    affected.update(_changed(prior, current))
    direct = affected.copy()
    affected.update(ask for rule in direct for ask in links[rule])
    # Siblings with the same emitted fact or selected consumer are possible
    # competitors. One hop avoids connecting every general quantity reader.
    linked = affected.copy()
    consumers = set()
    for (kind, value), users in edges.items():
        if kind in {"fact", "consumer"} and users & linked:
            affected.update(users)
            if kind == "consumer":
                consumers.add(value)
    affected.update(ask for rule in affected.copy() for ask in links[rule])
    # Literal category references in guards, consumers and fallback code
    # are possible dependencies even without a positive match in the trace.
    runtime = set()
    for project in (old, new):
        runtime_root = project.root.parents[1] / "src/rulekit"
        for area in ("kernel", "domains"):
            for path in (runtime_root / area).rglob("*.py"):
                if (categories | consumers).intersection(re.findall(r"[a-zA-Z_][a-zA-Z0-9_]*", path.read_text())):
                    runtime.add(str(path.relative_to(runtime_root / "kernel" if area == "kernel" else runtime_root)))
    return dict(kernel=sorted(runtime), changed=sorted(changed), generation_only=sorted(generation),
                categories=sorted(categories), words=sorted(words), consumers=sorted(consumers),
                direct=sorted(direct), affected=sorted(affected))


def history(folder):
    rows = {}
    if folder and folder.is_dir():
        for file in sorted(folder.glob("*.jsonl")):
            for line in file.read_text().splitlines():
                row = json.loads(line)
                rows[row["id"]] = row
    return rows


def recommend(commit, previous=None, root=ROOT):
    files = set(git("diff", "--name-only", "-z", commit, root=root).decode().split("\0"))
    files.update(git("ls-files", "-o", "--exclude-standard", "-z", root=root).decode().split("\0"))
    files.discard("")
    report = dict(changed=[], generation_only=[], categories=[], words=[], consumers=[],
                  direct=[], affected=[])
    if any(f.startswith(("packs/", "projects/curated/")) for f in files):
        try:
            with tempfile.TemporaryDirectory() as tmp:
                export_base(commit, tmp, root)
                report = analyse(load_project(Path(tmp) / "projects/curated"),
                                 load_project(root / "projects/curated"))
        except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, PackError, CompileError) as exc:
            report["unknown"] = str(exc)

    affected = set(report["affected"])
    selected = {Path(f).name for f in files if f.startswith("tests/test_") and (root/f).is_file()}
    relevant = set(report["categories"]) | affected | set(report["consumers"])
    # Surface forms and competing rules select both positive and negative tests.
    relevant.update(report["words"])
    shared = any(f.startswith(("src/rulekit/kernel/", "src/rulekit/domains/", "src/rulekit/data/", "packs/core-english/"))
                 for f in files)
    if affected or shared or report.get("kernel"):
        selected.update({"test_premise_ask_coverage.py", "test_scoped_premise_reviews.py",
                         "test_reviewed_scope_pairs.py", "test_ask_review_evidence.py"})
    if any(f.startswith("src/rulekit/generation/") for f in files):
        selected.add("test_scoped_ask_plans.py")
    if shared or report.get("kernel"):
        for glob in ("test_*deict*.py", "test_*scope*.py", "test_*guard*.py"):
            selected.update(p.name for p in (root / "tests").glob(glob))
    for path in (root/"tests").glob("test_*.py"):
        text = path.read_text()
        if (relevant.intersection(re.findall(r"[\w/-]+", text))
                or any(Path(f).stem in path.stem for f in files if f.endswith(".py"))):
            selected.add(path.name)
    seconds = {}
    for name, row in history(previous).items():
        seconds[name] = sum(row.get(phase, 0) for phase in ("setup", "call", "teardown"))
        seen = set(row["rules"]) | {x[0] for x in row["candidates"]}
        boundary = (shared or report.get("kernel")) and (row.get("guards") or row.get("declines"))
        if seen & affected or boundary or row["failed"]:
            selected.add(name)
    report.update(files=sorted(files), selected=sorted(selected), seconds=seconds,
                  observation_only=True, shared=shared)
    return report
