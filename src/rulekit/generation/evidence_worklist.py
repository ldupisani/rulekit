"""On-demand calculation review drafts. Reading a worklist never writes a judgment."""

from __future__ import annotations

from collections import Counter

from .ask_generation import _SearchBudget
from .calculations import ask_availability, scenario
from .reviews import validated_premise_candidates


def occurrence_key(row):
    before = tuple(row.get("context_before") or ())
    after = tuple(row.get("context_after") or ())
    # Reviewed suppliers carry the full text. Fresh parts carry only the occurrence.
    sentence = row["sentence"]
    if row.get("validated_review_id"):
        sentence = sentence.removeprefix(" ".join((*before, ""))).removesuffix(
            " ".join(("", *after))
        )
    return (
        row["target_rule"],
        sentence,
        before,
        after,
        tuple(sorted(row["target_bindings"].items())),
    )


def evidence_worklist(project, ask_id=None, *, seeds=(17, 29, 43)):
    """Keep alternative complete paths, deduplicate occurrences and preserve every use."""
    from .catalogue import Catalogue
    from .composition import composition_verifier

    if not seeds:
        raise ValueError("Specify at least one seed")
    catalogue = Catalogue(project.registry)
    if ask_id is not None and ask_id not in catalogue.calculations:
        raise ValueError("Select a calculation family")
    kinds = frozenset(
        step.production.rule_id
        for target, key in catalogue.calculations.items()
        if not ask_id or ask_id == target
        for plan in project.registry.notation.generation.get(key, ())
        for step in plan.steps
    )
    existing = (
        validated_premise_candidates(project, preserve_bindings_for=kinds, only_named_sources=True)
        if kinds
        else []
    )
    by_key = {}
    for r in existing:
        by_key.setdefault(occurrence_key(r), r["validated_review_id"])
    verify = composition_verifier(project)
    drafts = {}
    paths = []
    for family in ask_availability(project):
        if ask_id and family.id != ask_id:
            continue
        plans = project.registry.notation.generation[catalogue.calculations[family.id]]
        counts = Counter()
        for plan in plans:
            if "validated_premises" not in plan.modes:
                continue
            index = counts[plan.form]
            counts[plan.form] += 1
            seed = seeds[index % len(seeds)]
            # Preserve the ordinary seed mapping for alternative paths sharing a form.
            case = scenario(
                project,
                family.id,
                plan.form,
                "answerable",
                seed,
                None,
                {},
                64,
                _SearchBudget(48),
                path=index,
            )
            contextual = any(p["context_before"] for p in case.premises)
            batch = len(case.premises) + (2 if contextual else 0)
            use = dict(
                ask=family.id, form=plan.form, seed=seed, batch=batch, question=case.question
            )
            ids = []
            for part in case.premises:
                key = occurrence_key(part)
                candidate = dict(
                    part,
                    text=" ".join(
                        (*part["context_before"], part["sentence"], *part["context_after"])
                    ),
                )
                row = drafts.setdefault(
                    key, dict(candidate=candidate, batch=batch, review_id=by_key.get(key), uses=[])
                )
                row["batch"] = min(row["batch"], batch)
                row["uses"].append(use)
                context = part.get("context_before", ())
                if context:
                    prefix = case.premises[len(ids) - len(context) : len(ids)]
                    if tuple(context) != tuple(p["sentence"] for p in prefix):
                        raise ValueError("The draft lost its original context")
                    parent = project.registry.notation.antecedents[
                        catalogue.declarations[part["target_rule"]]
                    ]
                    row["dependencies"] = [
                        dict(
                            rule=p["target_rule"],
                            sentence=p["sentence"],
                            draft_id=ident,
                            antecedent=p["target_rule"] == project.registry.notation.suppliers[parent],
                            review_id=by_key.get(occurrence_key(p)),
                        )
                        for p, ident in zip(prefix, ids[-len(context) :], strict=True)
                    ]
                ids.append(row["candidate"]["id"])
            links = [by_key.get(occurrence_key(part)) for part in case.premises]
            paths.append(
                dict(
                    use,
                    occurrences=ids,
                    text=case.text,
                    sources=links,
                    **verify(family.id, plan.form, case.text, links),
                )
            )
    rows = sorted(drafts.values(), key=lambda r: (r["batch"], occurrence_key(r["candidate"])))
    return dict(drafts=rows, paths=paths, reviewed=sum(bool(r["review_id"]) for r in rows))
