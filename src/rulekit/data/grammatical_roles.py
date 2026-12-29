"""Compile closed positions once, retaining the same literal matcher and ordering."""

from .notation_roles import Role
from .schemas import MatchToken


# A lexical marker may have several senses. The requested function has
# to be licensed by at least one of them, even for a one-word role.
_ROLE_SENSES = {
    "article": {"article"},
    "determiner": {"article", "complementizer"},
    "rate": {"article", "quantifier", "rate"},
    "anaphor": {"pronoun"},
    "expletive": {"pronoun"},
    "binder": {"pronoun"},
    "operator": {"article", "pronoun", "quantifier"},
    "contraction": {"possessive"},
    "connector": {"conjunction", "complementizer", "wh_which"},
    "existential": {"existential"},
}


def collect_roles(packs, members, lexicon):
    roles = {}
    for pack in packs:
        for doc in pack.categories:
            for name, definition in doc.grammatical_roles.items():
                if name in roles:
                    raise ValueError(f"duplicate grammatical role {name}")
                words = []
                for category in definition.categories:
                    if not members.get(category):
                        raise ValueError(
                            f"{name}: missing or empty grammatical category {category}"
                        )
                    words.extend(members[category])
                words.extend(definition.forms)
                if not words or len(words) != len(set(words)):
                    raise ValueError(f"{name}: empty or repeated grammatical forms")
                grammatical = _ROLE_SENSES[definition.kind]
                for word in words:
                    if word not in lexicon or not grammatical.intersection(lexicon[word].senses):
                        raise ValueError(f"{name}: unlicensed grammatical form {word!r}")
                roles[name] = Role(definition.kind, tuple(words), tuple(definition.categories))
    return roles


def resolve_roles(rule, roles):
    """Never change a loaded pack in place. Other projects may share it."""

    def resolve(tokens, owner):
        result = []
        for token in tokens:
            if token.opt:
                group = resolve(token.opt, owner)
                if group is not token.opt:
                    token = token.model_copy(update={"opt": group})
            elif token.role:
                role = roles.get(token.role)
                if role is None:
                    raise ValueError(f"{rule.id}: unknown grammatical role {token.role}")
                if set(token.lit_options) - set(role.words):
                    raise ValueError(f"{rule.id}: surface outside {token.role}")
                words = token.lit_options or role.words
                if role.kind == "binder":
                    links = getattr(owner, "local_binders", {})
                    if token.capture_role != "pronoun" or not any(
                        token.slot == head or token.slot in dependents
                        for head, dependents in links.items()
                    ):
                        raise ValueError(f"{rule.id}: binder needs an explicit local variable")
                if role.kind == "contraction" and token.capture_role != "possessive":
                    raise ValueError(f"{rule.id}: contraction needs an explicit capture")
                if role.kind == "expletive" and (
                    token.capture_role != "pronoun"
                    or "refers" not in owner.satisfies.get(token.slot, ())
                ):
                    raise ValueError(f"{rule.id}: expletive needs a structural pronoun capture")
                token = MatchToken.model_validate(
                    {
                        **token.model_dump(exclude_defaults=True),
                        "lit": words[0] if len(words) == 1 else list(words),
                    }
                )
            result.append(token)
        return tokens if all(a is b for a, b in zip(tokens, result, strict=True)) else result

    match = {scope: resolve(tokens, rule) for scope, tokens in rule.match.items()}
    changes = {}
    if any(tokens is not rule.match[scope] for scope, tokens in match.items()):
        changes["match"] = match
    if getattr(rule, "alternate_forms", None):
        changes["alternate_forms"] = {
            name: spec.model_copy(update={"question": resolve(spec.question, spec)})
            for name, spec in rule.alternate_forms.items()
        }
    return rule.model_copy(update=changes) if changes else rule
