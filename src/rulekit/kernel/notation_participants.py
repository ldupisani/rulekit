"""Resolve explicit participants of closed calculation clauses in document order."""

from collections import defaultdict
from dataclasses import replace

from . import deixis
from .model import Unit
from .reference_bindings import compatible_mentions


def personal_forms(tokens, pos, role, reg):
    """Consume a subject or possessor without admitting arbitrary operand names."""
    word = tokens[pos].group()
    fold = word.casefold()
    if fold in role.words:
        direct = reg.notation.participants.get((role.kind, fold))
        yield pos + 1, direct or "reference:" + fold
        return
    end = pos + 1
    if reg.word_in_category(fold, "definite_article") and end < len(tokens):
        noun = tokens[end].group().casefold()
        if (
            getattr(tokens[end], "math", False)
            or not reg.word_in_category(noun, "person")
            or noun in reg.plural_to_singular
        ):
            return
        identity = "role:" + noun
        end += 1
    elif (
        word.isalpha()
        and word[:1].isupper()
        and word[1:].islower()
        and (fold not in reg.lexicon or "name" in reg.lexicon[fold].senses)
        and fold not in reg.plural_to_singular
        and fold not in reg.quarantine
    ):
        identity = "name:" + fold
    else:
        return
    if role.kind == "possessive":
        if end + 1 >= len(tokens):
            return
        mark, suffix = tokens[end : end + 2]
        if (
            getattr(mark, "math", False)
            or getattr(suffix, "math", False)
            or tokens[end - 1].end() != mark.start()
            or mark.end() != suffix.start()
            or not reg.word_in_category(
                (mark.group() + suffix.group()).replace("’", "'").casefold(), "possessive_clitic"
            )
        ):
            return
        end += 2
    yield end, identity


def singular_verb(actor, reg):
    if actor.startswith("reference:"):
        surface = actor.partition(":")[2]
        return reg.pronoun_agreement(surface, reg.lexicon[surface].number) == "singular"
    return actor.startswith(("name:", "role:"))


def bind_participants(premises, question, reg, journal):
    """Resolve one personal position per clause, within its own document."""
    candidates = {}
    mentions = defaultdict(list)
    order = [*premises, question]
    # An explicit subject of the governing ask can identify a pronoun in
    # its sole attached condition, in either surface order. Never consult
    # a later question for an assertion or override earlier discourse.
    if (
        len(premises) == 1
        and premises[0].assumption
        and question is not None
        and premises[0].question_host is question
        and question.calculation
        and dict(question.calculation.fields).get("actor", "").startswith(("name:", "role:"))
    ):
        order.reverse()
    for reading in order:
        if reading is None:
            continue
        parsed = reading.calculation or reading.operand_span
        if not parsed:
            continue
        fields = dict(parsed.fields)
        actor = fields.get("actor")
        if actor is None:
            continue
        units = [u for u in reading.units if u.features.get("operand") == "actor"]
        if not units:
            continue
        unit = units[-1] if actor.startswith("role:") and reading is not question else units[0]
        span = (units[0].span[0], units[-1].span[1])
        source = (
            reg.notation.readers[parsed.kind].id
            if reading is question
            else reg.notation.suppliers[parsed.kind]
        )
        origin = deixis.Origo(reading.sentence_index, span)
        if actor.startswith("reference:"):
            word = actor.partition(":")[2]

            def agrees(ref, _origin):
                return compatible_mentions(
                    ref.payload, [*mentions[ref.key], word], reg, personal=True
                )

            winner = deixis.resolve(
                candidates.values(),
                origin,
                filters=(agrees,),
                dimension=deixis.PERSON,
                journal=journal,
                source=source,
            )
            if winner:
                actor = winner.key
                mentions[actor].append(word)
                fields["actor"] = actor
                updated = replace(parsed, fields=tuple(sorted(fields.items())))
                if reading is question:
                    reading.calculation = updated
                else:
                    reading.operand_span = updated
        else:
            target = unit
            if actor.startswith(("name:", "role:")):
                head, _, noun = actor.partition(":")
                target = Unit(
                    unit.uid,
                    unit.words,
                    {
                        "senses": ["name" if head == "name" else "noun"],
                        "fold": noun,
                        "lemma": noun,
                        "number": "singular",
                    },
                )
            ref = deixis.Referent(deixis.PERSON, actor, target, reading.sentence_index, span)
            winner = deixis.resolve(
                [ref], origin, dimension=deixis.PERSON, journal=journal, source=source
            )
            if actor.startswith(("name:", "role:")):
                candidates[actor] = ref
        reading.record(
            "calculation-participant",
            unit,
            {"participant": actor if winner else None},
            "unique scoped participant" if winner else "unresolved personal reference",
            rule_id=source,
        )
