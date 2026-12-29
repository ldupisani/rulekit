"""Inventory grammatical positions, including unplanned notation expansions."""

from __future__ import annotations

from ..generation.fillers import _leaf_tokens


def _source(index, rule, scope, path):
    if not index:
        return None
    form = getattr(rule, "question_form", None)
    ref = index.ask_form_tokens.get((rule.id, form, path))
    if not ref:
        paths = (
            index.pattern_question_paths
            if scope == "question" and not form
            else index.rule_token_paths
        )
        ref = paths.get((rule.id, path))
    return {"path": str(ref.path), "line": ref.line} if ref else None


def audit_roles(reg, index=None):
    """Report declared alternatives and omission paths without inferring a binding."""
    personal = {"pronoun", "name", "entity", "proper_name", "possessive"}
    grammatical = {"pronoun", "article", "possessive"}
    closed = grammatical | {"complementizer", "existential"}
    grammar = reg.notation
    if grammar:
        for expansion in grammar.audit():
            roles = [
                {
                    "index": i,
                    "unclassified": c["token"] not in grammar.roles,
                    "function": grammar.roles[c["token"]].kind
                    if c["token"] in grammar.roles
                    else None,
                    "token": c["token"],
                    "alternatives": [f["surface"] for f in c["forms"]],
                    "roles": c["grammar"],
                    "fragments": c["fragments"],
                }
                for i, c in enumerate(expansion["components"])
                if c["grammar"] and (set(c["grammar"]) & grammatical or c["token"] in grammar.roles)
            ]
            yield {
                "reader": "notation",
                "rule": expansion["rule"],
                "pattern": expansion["pattern"],
                "positions": roles,
                "planned": expansion["planned"],
                "omissions": expansion["omissions"],
            }
    for rule in (*reg.rules, *reg.ask_forms):
        for scope, tokens in rule.match.items():
            positions = []
            for path, token, parents in _leaf_tokens(tokens):
                if token.syntax:
                    continue
                forms = [
                    w
                    for w in token.lit_options
                    if w in reg.lexicon and closed.intersection(reg.lexicon[w].senses)
                ]
                category = token.cat and grammatical.intersection(reg.cat_ancestors(token.cat))
                if (
                    token.role
                    or forms
                    or category
                    or token.type in personal
                    or token.article_on_qualifier
                ):
                    group = tokens
                    for n in path[:-1]:
                        group = group[n].opt
                    positions.append(
                        dict(
                            path=path,
                            slot=token.slot,
                            type=token.type,
                            category=token.cat,
                            literals=forms,
                            alternatives=token.lit_options,
                            role=token.role,
                            function=reg.grammatical_roles[token.role].kind if token.role else None,
                            unclassified=bool(forms and not token.role),
                            capture=token.capture_role,
                            satisfies=rule.satisfies.get(token.slot, ()),
                            bindings=getattr(rule, "bindings", {}).get(token.slot, {}),
                            binders=[
                                key
                                for key, slots in getattr(rule, "local_binders", {}).items()
                                if token.slot == key or token.slot in slots
                            ],
                            source=_source(index, rule, scope, path),
                            optional_groups=parents,
                            independently_optional=bool(parents and len(group) == 1),
                            optional=bool(parents),
                            article_on_qualifier=token.article_on_qualifier,
                        )
                    )
            if not any(t.syntax for t in tokens):
                yield dict(
                    reader="ordinary",
                    rule=rule.id,
                    scope=scope,
                    form=getattr(rule, "question_form", None),
                    positions=positions,
                )
