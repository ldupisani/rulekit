"""Targeted author checks and scheduled sweeps. Never write generation ledgers."""
from __future__ import annotations

import argparse
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path

from ..data.project import load_project
from ..generation import generate_candidate, list_rule_availability
from ..generation.fillers import GenerationError, _flat_sentence, _token_nodes
from ..generation.sample import _OptionalBindingConflict
from ..kernel.engine import solve
from .inventory import witness_seed


def parity():
    project = load_project("projects/curated")
    answers = []
    for row in project.suite_items():
        result = solve(row["text"], project.registry)
        answers.append([asdict(result.answer), [asdict(f) for f in result.store.facts]])
    answers.append([asdict(row) for row in list_rule_availability(project)])
    for seed in range(16):
        candidate = generate_candidate(project, rule_id="arithmetic/existential-premise-bare", seed=seed)
        answers.append(candidate.to_json())
    encoded = json.dumps(answers, sort_keys=True, default=str).encode()
    print(project.registry.fingerprint, sha256(encoded).hexdigest())


def combinations(rule):
    """Do not generate a separate case for a child of an omitted parent."""
    nodes = [(path, ancestors, token.generation_include)
             for path, token, ancestors in _token_nodes(_flat_sentence(rule) or [])
             if token.opt is not None]
    choices = {}

    def visit(index):
        if index == len(nodes):
            yield choices.copy()
            return
        path, ancestors, required = nodes[index]
        if any(not choices.get(parent) for parent in ancestors):
            yield from visit(index + 1)
            return
        for include in ((True,) if required else (False, True)):
            choices[path] = include
            yield from visit(index + 1)
        del choices[path]

    if nodes:
        yield from visit(0)


def cases(rule, rotation):
    if rotation:
        seed = int.from_bytes(sha256(f"{rotation}/{rule.id}".encode()).digest()[:4], "big")
        yield seed, None
        for choice in combinations(rule):
            yield seed, choice
    else:
        for seed in dict.fromkeys([0, 1, 2, 3, witness_seed(rule.id)]):
            yield seed, None


def generation(identifiers, rotation):
    project = load_project("projects/curated")
    available = {row.id: row for row in list_rule_availability(project)}
    rules = {rule.id: rule for rule in project.registry.rules}
    checked = conflicts = failures = 0
    for rule in sorted(available if rotation else identifiers):
        if rule not in available:
            continue  # removed or ask, checked through the coverage gate
        if not available[rule].supported:
            if not rotation:
                print("Unavailable", rule, available[rule].blockers)
                if available[rule].generation not in {"safety", "reader-only"}:
                    failures += 1
            continue
        for seed, choice in cases(rules[rule], rotation):
            print(rule, seed, choice, flush=True)
            try:
                candidate = generate_candidate(project, rule_id=rule, seed=seed,
                                               generation_mode="strict", _optional_choices=choice)
            except _OptionalBindingConflict:
                if choice is None:
                    raise
                conflicts += 1
                continue
            except GenerationError as exc:
                failures += 1
                print("Generation failed", rule, seed, exc)
                continue
            if not rotation:
                print(candidate.sentence)
            if (candidate.target_status != "matched" or not candidate.clean_reading
                    or candidate.grammar_deficiencies):
                failures += 1
                print("Unclean strict round trip", rule, seed, candidate.target_status)
            checked += 1
    print(f"{checked} generated cases, {conflicts} excluded combinations, {failures} failures")
    if failures:
        raise RuntimeError("Generation review required")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--parity", action="store_true")
    parser.add_argument("--rotation")
    parser.add_argument("--plan", type=Path)
    args = parser.parse_args()
    if args.parity:
        parity()
    else:
        generation(json.loads(args.plan.read_text())["changed"] if args.plan else [], args.rotation)
