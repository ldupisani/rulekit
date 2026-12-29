"""Category blast radius: what a category change can touch, BEFORE running.

The difg `pet` disaster: one category tag silently activated an unrelated
fallback and turned a correct decline into a confident wrong. Here category
consumers are declared gates, so the impact of a change is enumerable."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..data.registry import Registry
from ..data.schemas import AskRule, PatternRule


@dataclass
class BlastReport:
    category: str
    ancestors: list[str]
    member_words: list[str]
    gating_rules: list[str] = field(default_factory=list)  # rules whose gates admit these words
    context_synonyms: list[str] = field(default_factory=list)
    polarity: int | None = None
    antonym: str | None = None

    def summary(self) -> str:
        lines = [
            f"category {self.category!r}  (chain: {' -> '.join(self.ancestors)})",
            f"  members (deep): {len(self.member_words)} words"
            + (f" — {self.member_words[:12]}{'…' if len(self.member_words) > 12 else ''}" if self.member_words else ""),
        ]
        if self.polarity is not None:
            lines.append(f"  polarity: {self.polarity:+d} (antonym: {self.antonym})")
        if self.gating_rules:
            lines.append(
                f"  rules referencing this hierarchy ({len(self.gating_rules)}):"
            )
            for r in self.gating_rules:
                lines.append(f"    - {r}")
            lines.append(
                "  ^ dependencies include exclusions and generation preferences. Re-run the full"
                " suite diff after ANY membership change (a tag is global state)."
            )
        else:
            lines.append("  no pattern rules currently gate on this hierarchy")
        if self.context_synonyms:
            lines.append(f"  context synonyms gated here: {self.context_synonyms}")
        return "\n".join(lines)


def _rule_gates(rule: PatternRule | AskRule) -> list[str]:
    gates = []
    for seq in rule.match.values():
        flat = seq if seq and not isinstance(seq[0], list) else [t for s in seq for t in s]
        for tok in flat:
            cat = getattr(tok, "cat", None)
            if cat:
                gates.append(cat)
            if getattr(tok, "opt", None):
                for sub in tok.opt:
                    if sub.cat:
                        gates.append(sub.cat)
    return gates


def category_references(rule, categories, roles=None):
    """Explicit admission, exclusion, reference and generation edges.

    Keep the narrower positive-gate iterator separate: a negative predicate
    is a dependency, but does not license a noun in a matched slot.
    """
    def visit(value, field=None):
        if isinstance(value, dict):
            for key, child in value.items():
                if key == "role" and roles and isinstance(child, str) and child in roles:
                    yield from roles[child].categories
                if key in {"description", "lit", "example", "slot", "id", "fields"}:
                    continue
                yield from visit(child, key if field not in {"slots", "qualifiers"} else field)
        elif isinstance(value, (tuple, list)):
            for child in value:
                yield from visit(child, field)
        elif isinstance(value, str) and value in categories:
            if field and (field.endswith(("cat", "category", "categories")) or field in {
                "slots", "qualifiers", "span_blocks", "span_blocks_infinitive_after", "blocks_skipped", "unit", "routes",
                "generation_qualifier_cat", "type",
            }):
                yield value

    return set(visit(rule.model_dump(exclude_none=True, exclude_defaults=True, warnings=False)))


def blast_radius(reg: Registry, category: str) -> BlastReport:
    ancestors = reg.cat_ancestors(category)
    hierarchy = set(ancestors) | set(reg.cat_descendants(category))
    # Included categories are dependency edges too, including transitive unions.
    while True:
        parents = {parent for parent, children in reg.category_includes.items()
                   if hierarchy.intersection(children)}
        extra = {a for parent in parents for a in reg.cat_ancestors(parent)} - hierarchy
        if not extra:
            break
        hierarchy.update(extra)
    report = BlastReport(
        category=category,
        ancestors=ancestors,
        member_words=reg.cat_members_deep(category),
        polarity=reg.category_polarity.get(category),
        antonym=reg.category_antonyms.get(category),
    )
    # Any form can bring its rule into scope for these category changes.
    report.gating_rules = list(dict.fromkeys(
        rule.id for rule in (*reg.rules, *reg.ask_forms)
        if hierarchy.intersection(category_references(rule, reg.category_parents, reg.grammatical_roles))
    ))
    if reg.notation:
        report.gating_rules = sorted(set(report.gating_rules) | {
            p.rule_id for p in reg.notation.productions()
            if any(cat in hierarchy for _, cat in reg.notation.category_roles(p))
        })
    for concept, (gate, _forms) in sorted(reg.context_synonyms.items()):
        if gate in hierarchy:
            report.context_synonyms.append(concept)
    return report
