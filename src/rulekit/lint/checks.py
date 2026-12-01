"""Assorted static checks: overrides hygiene, quarantine references,
unused categories, literal-token hygiene, and consumer/fact cross-references."""

from __future__ import annotations

import ast
from collections import Counter
from functools import lru_cache
from pathlib import Path

from ..data.registry import Registry
from ..kernel.patterns import SKIPPABLE_SENSES
from .blast_radius import _rule_gates
from .overlap import Finding


@lru_cache(maxsize=1)
def _known_kernel_batch_kinds() -> frozenset[str]:
    """BatchEvidence kind strings recognized by kernel code or declared on consumers."""
    from ..kernel.consumers import DECLARED_BATCH_KINDS

    known: set[str] = set(DECLARED_BATCH_KINDS)
    kernel_root = Path(__file__).resolve().parents[1] / "kernel"
    for py_file in sorted(kernel_root.rglob("*.py")):
        try:
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                value = node.value
                if len(value) >= 3 and value[0].islower() and " " not in value:
                    known.add(value)
    return frozenset(known)


def _consumer_and_batch_checks(reg: Registry) -> list[Finding]:
    """Cross-check YAML asks and batch_evidence kinds against registered kernel code."""
    from ..kernel.consumers import CONSUMERS, INTERNAL_CONSUMERS

    findings: list[Finding] = []
    ask_consumer_counts: Counter[str] = Counter()

    def _check_consumer(ask_id: str, name: str | None) -> None:
        if not name:
            return
        ask_consumer_counts[name] += 1
        if name not in CONSUMERS:
            findings.append(
                Finding(
                    "error",
                    "unknown-consumer",
                    f"{ask_id} routes to unregistered consumer {name!r}",
                )
            )
        elif name in INTERNAL_CONSUMERS:
            findings.append(
                Finding(
                    "error",
                    "internal-consumer-ask",
                    f"{ask_id} routes directly to internal consumer {name!r}",
                )
            )

    for ask in reg.asks:
        _check_consumer(ask.id, ask.resolves.get("consumer"))
        for choice in ask.interpretations or ():
            _check_consumer(ask.id, choice.resolves.get("consumer"))

    known_batch = _known_kernel_batch_kinds()
    batch_subkinds: Counter[str] = Counter()
    for rule in reg.rules:
        for emit in rule.emits:
            if emit.fact != "batch_evidence":
                continue
            kind = emit.fields.get("kind")
            if not isinstance(kind, str) or not kind or kind.startswith("{"):
                continue
            batch_subkinds[kind] += 1
            if kind not in known_batch:
                findings.append(
                    Finding(
                        "error",
                        "batch-evidence-unknown-kind",
                        f"{rule.id} emits batch_evidence kind {kind!r} which is not "
                        "recognized by any kernel consumer or declared in batch_kinds",
                    )
                )

    if ask_consumer_counts:
        single_ask = sum(1 for count in ask_consumer_counts.values() if count == 1)
        findings.append(
            Finding(
                "info",
                "consumer-fan-in",
                f"{len(ask_consumer_counts)} distinct consumers across {len(reg.asks)} asks "
                f"({single_ask} single-ask); {len(batch_subkinds)} batch_evidence subkinds",
            )
        )
    return findings


def _all_tokens(rule) -> list:
    """Every match token, INCLUDING inside `opt:` groups.

    The recursion is the point, and it is FULLY recursive rather than one level
    deep: every dead literal found in this repo lived in an `opt:` group, where
    the no-op is invisible (the group simply never fires and the rule still
    matches without it) — and two of them are nested an `opt:` inside an `opt:`,
    which a single-level walk silently misses.
    """
    out: list = []

    def walk(tokens):
        for tok in tokens:
            out.append(tok)
            walk(getattr(tok, "opt", None) or ())

    for seq in rule.match.values():
        flat = seq if seq and not isinstance(seq[0], list) else [t for s in seq for t in s]
        walk(flat)
    return out


def _literal_checks(reg: Registry) -> list[Finding]:
    """Hygiene for `lit` tokens and `lit` ALTERNATIONS.

    Two findings, and the split matters:

    A WHOLLY dead literal — every option skippable-sensed, no `consume_skipped`
    — is NOT a finding here: `compile_registry` refuses such a pack outright,
    so this module can never see one. That is the stronger enforcement and the
    only one, which is why nothing duplicates it.

    - `partially-dead-alternation`: SOME but not all options are dead. The
      token still fires, silently narrowed to its live options — a mistake the
      alternation primitive newly makes possible.
    - `alternation-should-be-category`: every option shares a root sense, so a
      CATEGORY would have fitted. Warning, never error: a category name is
      addressable by `span_blocks` and visible to blast-radius analysis, so it
      is the better tool when available — but there are legitimate exceptions
      (an alternation whose members need per-member payloads a category cannot
      carry). The check forces the author to state which case they are in.
    """
    findings: list[Finding] = []
    for rule in list(reg.rules) + list(reg.asks):
        for tok in _all_tokens(rule):
            opts = tok.lit_options
            if not opts or tok.consume_skipped:
                continue
            entries = {o: reg.lexicon.get(o) for o in opts}
            # a word the lexicon does not know is not dead — it simply has no
            # sense to be skippable, and packs may rely on unlexicalised forms
            dead = {
                o for o, e in entries.items()
                if e is not None and set(e.senses) <= SKIPPABLE_SENSES
            }
            # NOTE: a WHOLLY dead literal is not reported here. `compile_registry`
            # refuses to build a registry containing one, and `rulekit lint`
            # needs a compiled registry — so a check for it could never fire.
            # One enforcement point, at load.
            if dead == set(opts):
                continue
            if dead:
                findings.append(
                    Finding("warning", "partially-dead-alternation",
                            f"{rule.id} alternation {list(opts)} has skippable-only "
                            f"option(s) {sorted(dead)} that can never match — the "
                            "token is silently narrowed to the rest")
                )
            if len(opts) > 1:
                roots = []
                for o, e in entries.items():
                    roots.append(set(e.senses) if e is not None else set())
                shared = set.intersection(*roots) if roots else set()
                # articles/punct are pure skeleton — 'a'/'an' sharing the
                # `article` sense is allomorphy, not a class worth naming
                shared -= SKIPPABLE_SENSES
                if shared:
                    findings.append(
                        Finding("warning", "alternation-should-be-category",
                                f"{rule.id} alternation {list(opts)} shares the sense "
                                f"{sorted(shared)!r} — a CATEGORY would fit, and unlike "
                                "an alternation a category is refusable by `span_blocks` "
                                "and visible to blast-radius. Say why if not")
                    )
    return findings


def lint_checks(reg: Registry) -> list[Finding]:
    findings: list[Finding] = _literal_checks(reg)
    findings.extend(_consumer_and_batch_checks(reg))
    rule_ids = {r.id for r in reg.rules}

    for rule in reg.rules:
        if rule.overrides:
            target = rule.overrides.get("rule")
            reason = rule.overrides.get("reason")
            if target not in rule_ids:
                findings.append(
                    Finding("error", "override-dangling",
                            f"{rule.id} overrides unknown rule {target!r}")
                )
            if not reason:
                findings.append(
                    Finding("error", "override-unreasoned",
                            f"{rule.id} overrides {target!r} without a reason")
                )
            else:
                findings.append(
                    Finding("info", "override",
                            f"{rule.id} overrides {target} — goal is zero of these")
                )

    used_gates: set[str] = set()
    for rule in list(reg.rules) + list(reg.asks):
        used_gates.update(_rule_gates(rule))
    for cat in sorted(reg.category_parents):
        in_hierarchy_of_used = any(
            cat in reg.cat_ancestors(g) or g in reg.cat_ancestors(cat)
            for g in used_gates
            if g in reg.category_parents
        )
        has_polarity = cat in reg.category_polarity
        has_ctx = any(gate == cat for gate, _ in reg.context_synonyms.values())
        if not in_hierarchy_of_used and not has_polarity and not has_ctx:
            findings.append(
                Finding("info", "category-unused",
                        f"category {cat!r} has no gating rule, polarity, or "
                        "context synonym yet")
            )
    return findings
