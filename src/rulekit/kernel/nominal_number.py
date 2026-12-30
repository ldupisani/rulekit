"""Resolve shared noun forms from evidence local to the nominal occurrence."""

from __future__ import annotations

from dataclasses import dataclass

from ..data.registry import Registry
from .class_scope import occurrence_id
from .model import Provenance, Reading, Unit
from .obligations import subject_modifier_end


@dataclass(frozen=True)
class NominalChoice:
    id: str
    sentence: int
    anchor: str
    options: tuple[str, ...]
    labels: tuple[str, ...]
    selected: str | None = None
    origin: str = "ordinary"
    dimension: str = "nominal"
    rule: str = "reference/nominal"


def _choice(document, reading, unit, anchor, options, labels, identities, rule):
    source = Provenance(source=rule, sentence=reading.sentence_index,
                        assumption=reading.assumption)
    prefix = tuple((r.text, r.assumption) for r in document.readings
                   if r.sentence_index <= reading.sentence_index)
    key = occurrence_id(source, (prefix, unit.uid, identities), "nominal")
    requested = document.premise_readings.get(key)
    if requested is not None and requested != "unresolved" and requested not in options:
        raise ValueError("unknown nominal reference")
    choice = NominalChoice(
        key, reading.sentence_index, anchor, options, labels,
        requested if requested in options else None, "confirmed" if requested is not None else "ordinary",
        rule=rule,
    )
    document.nominal_choices[key] = choice
    return choice


def confirm_number(document, reading, unit):
    """An open grammatical choice can settle agreement, never an amount."""
    options = tuple(unit.features["number_options"])
    choice = _choice(document, reading, unit, f"Number of “{unit.surface}”", options,
                     tuple(n.capitalize() for n in options), options, "reference/number")
    if not choice.selected:
        return False
    source = number_source(reading, unit, "confirmed", choice.selected)
    reading.record("confirm-noun-number", unit, {
        "number": choice.selected, "number_sources": (*unit.features["number_sources"], source),
    }, "grammatical number confirmed for this mention only")
    return True


def choose_reference(document, reading, unit, candidates, group=None):
    """Select only among attested antecedents for this occurrence in this prefix."""
    if document is None or any(c.binding_block for c in candidates):
        return None
    choices = {f"mention-{c.sentence}-{c.payload.uid}": c for c in candidates}
    labels = [f"{c.payload.surface} · sentence {c.sentence + 1}" for c in candidates]
    if group:
        choices["participants"] = group
        labels.append("Participants · " + ", ".join(u.surface for u in group.payload))
    if len(choices) < 2:
        return None
    choice = _choice(document, reading, unit, f"Referent of “{unit.surface}”",
                     tuple(choices), tuple(labels), tuple(c.key for c in choices.values()), NominalChoice.rule)
    if unit.features.get("nominal_choice") != choice.id:
        reading.record("nominal-reference", unit, {
            "nominal_choice": choice.id,
            "possible_objects": () if choice.selected else tuple(sorted({c.payload.features["lemma"]
                                                                         for c in candidates})),
            "reference_options": tuple(number_source(document.readings[c.sentence], c.payload,
                                                       "candidate", c.payload.features.get("number"))
                                       for c in candidates),
        }, "confirmed antecedent" if choice.selected else "several antecedents are available")
    return choices.get(choice.selected)


def number_source(reading: Reading, unit: Unit, kind: str, number: str | None) -> dict:
    return {"kind": kind, "number": number, "sentence": reading.sentence_index,
            "uid": unit.uid, "surface": unit.surface}


def pending_reference(document, query, reg):
    """Offer clarification only when a competing object affects the requested ledger."""
    from .answer import ClarificationOption, ClarificationRequest, SemanticNode
    from .model import Predication
    from .totals import _unmeasured_change

    if not document.nominal_choices or not query:
        return None
    for p in document.store.by_kind(Predication):
        if (query.get("entity") != p.subject or query.get("measure") not in (p.possible_objects or ())
                or not _unmeasured_change(p, document.store, reg)):
            continue
        for u in document.readings[p.provenance.sentence].units:
            if u.features.get("possible_objects") != p.possible_objects:
                continue
            choice = document.nominal_choices.get(u.features.get("nominal_choice"))
            if choice and choice.origin == "ordinary":
                return ClarificationRequest(
                    f"What does “{u.surface}” refer to in sentence {choice.sentence + 1}?",
                    tuple(ClarificationOption(option, label, "Identify the object of the event.",
                                              SemanticNode("nominal-reference", (("target", option),)))
                          for option, label in zip(choice.options, choice.labels)),
                    premise_id=choice.id,
                )
    return None


def _role(reg: Registry, form: str, role: str) -> bool:
    marker = reg.grammatical_roles.get(role)
    return marker is not None and form in marker.words


def _comparison_source(reading, index, reg):
    """The comparison standard must itself be bare and adjacent to the link."""
    units = reading.units
    if (index < 3 or units[index - 2].sense() != "noun"
            or units[index].features.get("owner") or "value" in units[index].features):
        return None
    link, modifier = units[index - 1], units[index - 3]
    if reg.unit_in_category(link, "relational_marker"):
        if not reg.unit_in_category(modifier, "quantity_bound_comparative"):
            return None
    elif reg.unit_in_category(link, "equative_marker"):
        if not reg.unit_in_category(modifier, "vague_unquantified_determiner"):
            return None
    else:
        return None
    if units[index - 2].features.get("number") == "plural":
        return number_source(reading, link, "comparison", "plural")
    return None


def _nominal_sources(reading: Reading, index: int, reg: Registry):
    units = reading.units
    noun = units[index]
    if noun.features.get("value_kind") == "count":
        # The count pass attached the cardinal to this head, including zero.
        yield number_source(reading, noun, "cardinal", noun.features["number"])
    if (not reg.unit_in_category(noun, "invariant_unit_label")
            and any(reg.word_in_category(word, "plural_quantity_adjective")
                    for word in noun.features.get("reference_qualifiers", ()))):
        # A condensed modifier may itself be sentence-initial.
        yield number_source(reading, noun, "quantifier", "plural")
        return
    if not index:
        return
    marker = units[index - 1]
    if index >= 2 and reg.unit_in_category(marker, "quantity_bound_comparative"):
        amount = units[index - 2]
        if amount.sense() == "value":
            yield number_source(reading, amount, "difference",
                                "singular" if amount.features["value"] == 1 else "plural")
        elif reg.unit_in_category(amount, "vague_unquantified_determiner"):
            marker = amount
    if reg.unit_in_category(marker, "vague_unquantified_determiner"):
        yield number_source(reading, marker, "quantifier", "plural")
        return
    if reg.unit_in_category(noun, "invariant_unit_label"):
        return  # a measure label does not introduce a countable individual
    if (marker.sense() == "verb" and reg.unit_in_category(marker, "enumeration_action")
            and any(o.need == "dobj" and o.target is noun for o in marker.obligations())
            and not noun.features.get("owner") and "value" not in noun.features):
        # An enumeration takes a bare count collection. It supplies no
        # cardinal, completeness assumption or individual antecedent.
        yield number_source(reading, marker, "enumeration", "plural")
        return
    if (noun.features.get("owner") and marker.features.get("value_kind") == "multiplier"
            and marker.features.get("value", 1) > 1 and index >= 2
            and any(o.need == "scales" and o.target is noun for o in marker.obligations())
            and (reg.unit_in_category(units[index - 2], "possession_state")
                 or reg.unit_in_category(units[index - 2], "relational_marker"))
            and not reg.unit_in_category(noun, "mass_quantity_noun")):
        # A scaled holding supplies a count standard. The possessor alone
        # supplies no evidence of the number of things held.
        yield number_source(reading, marker, "scaled-collection", "plural")
        return
    if source := _comparison_source(reading, index, reg):
        yield source
        return
    fold = marker.features.get("fold", "")
    if (index >= 2 and reg.unit_in_category(marker, "partitive")
            and reg.unit_in_category(units[index - 2], "nominal_count_comparison_head")):
        yield number_source(reading, units[index - 2], "count-head", "plural")
        return
    if (index >= 3 and reg.word_in_category(fold, "definite_article")
            and reg.unit_in_category(units[index - 2], "partitive")):
        # The selected member and the source collection have distinct heads.
        selector = units[index - 3]
        if (selector.sense() == "value"
                or any(reg.unit_in_category(selector, cat) for cat in (
                    "partitive_distributive_quantifier", "plural_quantity_quantifier",
                    "joint_pair_quantifier", "vague_unquantified_determiner"))):
            yield number_source(reading, selector, "partitive", "plural")
            return
    if reg.unit_in_category(marker, "additive_indefinite_determiner"):
        if "value" not in noun.features:
            yield number_source(reading, marker, "additional-item", "singular")
        return
    if reg.word_in_category(fold, "indefinite_article"):
        yield number_source(reading, marker, "article", "singular")
    elif reg.word_in_category(fold, "distributive_quantifier"):
        yield number_source(reading, marker, "distributive", "singular")
    elif reg.word_in_category(fold, "plural_quantity_quantifier"):
        yield number_source(reading, marker, "quantifier", "plural")
    elif _role(reg, fold, "demonstrative"):
        # A clause linker between a matrix predicate and its complement
        # is not evidence about the complement's subject.
        if (marker.sense() == "article" or index == 1 or units[index - 2].sense() == "preposition"
                or (units[index - 2].sense() == "verb"
                    and not reg.unit_in_category(units[index - 2], "clausal_attitude_verb")
                    and any(o.need == "dobj" and o.target is noun for o in units[index - 2].obligations())
                    and not any(u.sense() == "verb" for u in units[index + 1:]))):
            yield number_source(reading, marker, "demonstrative", "singular")
    elif _role(reg, fold, "proximal_plural") or _role(reg, fold, "distal_plural"):
        yield number_source(reading, marker, "demonstrative", "plural")
    else:
        if reg.word_in_category(fold, "definite_article") and index >= 2:
            marker = units[index - 2]
        if reg.unit_in_category(marker, "plural_subject_quantifier"):
            # A totalizer also modifies mass readings. Do not manufacture
            # plural individuals when such a reading is live.
            if not reg.unit_in_category(noun, "mass_quantity_noun"):
                yield number_source(reading, marker, "quantifier", "plural")


def _agreement_sources(reading: Reading, index: int, reg: Registry):
    """Use an attached finite predicate, never the nearest verb's default."""
    units = reading.units
    noun = units[index]
    if reg.unit_in_category(noun, "invariant_unit_label"):
        return
    start = index
    while start and units[start - 1].sense() in {"article", "quantifier", "adjective"}:
        start -= 1
    if (start and units[start - 1].sense() == "conjunction"
            and not (start > 1 and units[start - 2].sense() == "punct")):
        return
    # With a fractional subject the complement controls agreement. A
    # containing noun, measure or subgroup can instead agree independently.
    fractional = (start >= 2 and reg.unit_in_category(units[start - 1], "partitive")
                  and units[start - 2].sense() == "fraction")
    if not fractional and ((start and units[start - 1].sense() == "preposition") or any(
            ob.need == "object" and ob.target is noun
            for prep in units if prep.sense() == "preposition" for ob in prep.obligations())):
        return
    for i, verb in enumerate(units):
        if verb.sense() != "verb":
            continue
        subject = next((ob for ob in verb.obligations() if ob.need == "subject"), None)
        finite = verb
        if subject and subject.target is noun and i > index:
            start_predicate = subject_modifier_end(reading, noun, verb, reg) or index + 1
            between = units[start_predicate:i]
            if (len(between) == 1 and between[0].sense() == "complementizer"
                    and _role(reg, between[0].features["fold"], "relative_link")):
                between = []
            if any(u.sense() not in {"adverb", "auxiliary"} for u in between):
                continue
            if start and units[start - 1].sense() in {"modal", "auxiliary"}:
                finite = units[start - 1]
            else:
                finite = next((u for u in between if u.sense() == "auxiliary"), verb)
        elif (i == 0 and start == 1 and subject and not subject.met
              and reading.text.rstrip().endswith("?") and reg.unit_in_category(verb, "copula")
              and any(ob.need == "dobj" and ob.target is noun for ob in verb.obligations())
              and not (units[index + 1:] and units[index + 1].sense() == "conjunction")):
            # Inversion leaves the fronted copula's subject open. Its first
            # nominal is the subject only in this direct question frame.
            pass
        else:
            continue
        entry = reg.lexicon.get(finite.features.get("fold", ""))
        if entry and (number := entry.number_for_sense(finite.sense())):
            yield number_source(reading, finite, "agreement", number)


def resolve_nominal_numbers(reading: Reading, reg: Registry) -> None:
    for index, unit in enumerate(reading.units):
        if unit.features.get("mass_aggregate"):
            if (index and reading.text.rstrip().endswith("?")
                    and reg.unit_in_category(reading.units[index - 1], "vague_unquantified_determiner")
                    and "value" not in unit.features):
                source = number_source(reading, reading.units[index - 1], "aggregate", "plural")
                reading.record("resolve-noun-number", unit,
                               {"number": "plural", "number_sources": (source,)},
                               "quantity question about the countable subtypes of a mass category")
            continue
        if not unit.features.get("number_options") or unit.sense() != "noun":
            continue
        sources = [number_source(reading, unit, "shared-form", None)]
        sources.extend(_nominal_sources(reading, index, reg))
        sources.extend(_agreement_sources(reading, index, reg))
        values = {s["number"] for s in sources if s["number"]}
        number = next(iter(values)) if len(values) == 1 else None
        status = "conflict" if len(values) > 1 else number or "unresolved"
        reading.record(
            "resolve-noun-number", unit,
            {"number": number, "number_sources": tuple(sources), "number_conflict": len(values) > 1},
            f"{unit.surface!r}: {status} (" + ", ".join(
                f"{s['kind']} {s['surface']!r}" for s in sources
            ) + ")",
        )


def mark_event_quantities(reading: Reading, reg: Registry) -> None:
    """A single countable object of a completed exchange licenses one event unit.

    Keep the noun uncounted. A state only introduces an existential description.
    The event projection belongs exclusively to its own governing predicate.
    """
    from .patterns import is_finite_verb_form

    units = reading.units
    if (reading.native_operand or reading.text.rstrip().endswith("?")
            or any(u.sense() == "punct" for u in units[:-1])):
        return
    verbs = [(i, u) for i, u in enumerate(units) if u.sense() == "verb"]
    if len(verbs) != 1:
        return
    i, verb = verbs[0]
    if i not in (1, 2) or (i == 2 and not reg.unit_in_category(units[0], "definite_article")):
        return
    subject = units[i - 1]
    if (subject.sense() not in {"name", "noun", "pronoun"}
            or not any(o.need == "subject" and o.target is subject for o in verb.obligations())
            or not is_finite_verb_form(verb.features.get("fold", ""), verb.features.get("lemma", ""), reg)):
        return
    transfer = reg.unit_in_category(verb, "transfer_out")
    state = reg.unit_in_category(verb, "possession_state")
    if not (state or transfer or reg.unit_in_category(verb, "acquire")
            or reg.unit_in_category(verb, "lose")):
        return
    tail = [u for u in units[i + 1:] if u.sense() != "punct"]
    recipient = None
    if transfer and len(tail) in (2, 3) and tail[0].sense() == "name":
        recipient = tail[0]
        tail = tail[1:]
    elif (transfer and len(tail) in (3, 4) and reg.unit_in_category(tail[-2], "distribution_destination")
          and tail[-1].sense() == "name"):
        recipient = tail[-1]
        tail = tail[:-2]
    if (recipient and tail[-1].sense() == "noun" and "value" not in tail[-1].features
            and reg.unit_in_category(tail[-1], "transfer_theme")
            and (len(tail) == 1 or tail[0].sense() in {"quantifier", "article"})
            and not reg.unit_in_category(tail[0], "indefinite_article")
            and not reg.unit_in_category(tail[0], "additive_indefinite_determiner")):
        reading.record("unmeasured-transfer", verb,
                       {"transfer_theme_uid": tail[-1].uid, "transfer_recipient_uid": recipient.uid},
                       "the transfer has two participants and no stated amount")
        return
    if len(tail) != 2:
        return
    marker, item = tail
    if not (reg.unit_in_category(marker, "indefinite_article")
            or reg.unit_in_category(marker, "additive_indefinite_determiner")):
        return
    if (item.sense() != "noun" or item.features.get("number") != "singular"
            or "value" in item.features or item.features.get("owner")
            or item.features.get("lemma") not in reg.singular_to_plural
            or reg.unit_in_category(item, "invariant_unit_label")
            or reg.unit_in_category(item, "mass_quantity_noun")
            or not reg.unit_in_category(item, "counted_holding_item")):
        return
    if state:
        reading.record("existential-object", item, {"existential_description": True},
                       "a singular description supplies no exact holding total")
    else:
        reading.record("event-singleton", item,
                       {"event_singleton": verb.uid, "event_determiner": marker.uid},
                       "one countable object in this predicate only")
