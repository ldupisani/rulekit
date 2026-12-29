"""Closed grammatical roles used by both the span reader and its realizer."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Role:
    kind: str
    words: tuple[str, ...]
    categories: tuple[str, ...]

    @property
    def personal(self):
        return self.kind in ("subject", "possessive")


def participant_forms(documents, members, lexicon):
    direct = {}
    subjects = {
        "speaker": "first_person_singular_pronoun",
        "speaker_group": "first_person_plural_pronoun",
        "addressee": "second_person_pronoun",
    }
    for doc in documents:
        for key, pair in doc.participants.items():
            for kind, category in (
                ("subject", subjects[key]),
                ("possessive", "externally_deictic_possessive_determiner"),
            ):
                word = getattr(pair, kind)
                if (
                    word not in members.get(category, ())
                    or word not in lexicon
                    or "pronoun" not in lexicon[word].senses
                    or (kind, word) in direct
                    or key in (k for (role, _), k in direct.items() if role == kind)
                ):
                    raise ValueError(f"invalid {key} {kind} form {word}")
                direct[kind, word] = key
    return direct


def compile_role(token, participants, members, lexicon):
    kind, _, key = token[1:].partition(".")
    if kind in ("subject", "possessive"):
        preferred = next(
            (w for (role, w), k in participants.items() if k == key and kind == role), None
        )
        if not preferred:
            raise ValueError(f"unknown participant role {token}")
        anaphors = "anaphoric_person_subject" if kind == "subject" else "anaphoric_person_possessive"
        alternatives = [w for (role, w) in participants if role == kind]
        alternatives.extend(members.get(anaphors, ()))
        direct = (
            (
                "first_person_singular_pronoun",
                "first_person_plural_pronoun",
                "second_person_pronoun",
            )
            if kind == "subject"
            else ("externally_deictic_possessive_determiner", "possessive_clitic")
        )
        return Role(
            kind,
            tuple(dict.fromkeys([preferred, *alternatives])),
            (*direct, anaphors, "person", "definite_article"),
        )
    if kind == "present" and key:
        base = members.get(key, ())
        if len(base) != 1 or base[0] not in lexicon or "verb" not in lexicon[base[0]].senses:
            raise ValueError(f"expected a single base verb category for {token}")
        singular = [
            w
            for w, e in lexicon.items()
            if e.verb
            and e.verb.lemma == base[0]
            and (e.verb.number or e.number) == "singular"
            and "verb" in e.senses
        ]
        if len(singular) != 1:
            raise ValueError(f"need one singular inflection for {token}")
        return Role(kind, (base[0], singular[0]), (key,))
    if kind == "definite" and key in ("singular", "plural") and members.get("definite_article"):
        return Role(kind, tuple(members["definite_article"]), ("definite_article",))
    if kind == "backref" and key:
        cats = ("impersonal_possessive_reference", "group_possessive_determiner")
        if all(members.get(c) for c in cats):
            return Role(kind, tuple(w for c in cats for w in members[c]), cats)
    if kind == "reference" and key and members.get("definite_article"):
        return Role(kind, tuple(members["definite_article"]), ("definite_article",))
    article = {
        "indefinite": ("indefinite_article",),
        "definite": ("definite_article",),
        "description": ("indefinite_article", "definite_article"),
    }
    if kind in article and token == "^" + kind and all(members.get(c) for c in article[kind]):
        return Role(kind, tuple(w for cat in article[kind] for w in members[cat]), article[kind])
    raise ValueError(f"unknown grammatical role {token}")
