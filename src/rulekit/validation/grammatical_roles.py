"""Inventory grammatical positions, including unplanned notation expansions."""

from __future__ import annotations

from ..generation.fillers import _leaf_tokens


def audit_roles(reg):
    """Report declared alternatives and omission paths without inferring a binding."""
    personal = {"pronoun", "name", "entity", "proper_name", "possessive"}
    grammatical = {"pronoun", "article", "possessive"}
    grammar = reg.notation
    if grammar:
        for expansion in grammar.audit():
            roles = [
                {
                    "index": i,
                    "token": c["token"],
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
                    if w in reg.lexicon and grammatical.intersection(reg.lexicon[w].senses)
                ]
                category = token.cat and grammatical.intersection(reg.cat_ancestors(token.cat))
                if forms or category or token.type in personal or token.article_on_qualifier:
                    positions.append(
                        dict(
                            path=path,
                            slot=token.slot,
                            type=token.type,
                            category=token.cat,
                            literals=forms,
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
