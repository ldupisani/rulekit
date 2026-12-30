"""Construction and discourse reference links with pack-owned form agreement.

Agreement does not discover an antecedent. A complete grammar declares that
link; this module validates it without guessing personal properties of names.
Candidate projections never mutate the reading while rules are being tried.
"""

from collections import defaultdict

from ..data.registry import Registry
from .model import Obligation, Unit
from .reference_identity import reference_from_unit


def _noun_referent_paradigm(lemma: str, reg: Registry) -> str | None:
    if reg.word_in_category(lemma, "feminine_referent_noun"):
        return "third-person-feminine"
    if reg.word_in_category(lemma, "masculine_referent_noun"):
        return "third-person-masculine"
    return None


def _noun_allowed_paradigms(lemma: str, reg: Registry) -> frozenset[str] | None:
    required = _noun_referent_paradigm(lemma, reg)
    if required is not None:
        return frozenset({required})
    if reg.word_in_category(lemma, "person"):
        return frozenset({
            "third-person-masculine",
            "third-person-feminine",
            "third-person-neutral",
        })
    if not reg.word_in_category(lemma, "animate"):
        return frozenset({
            "third-person-impersonal",
            "third-person-neutral",
        })
    return None


def anaphoric_forms_agree(
    surfaces: list[str],
    number: str | None,
    reg: Registry,
    *,
    required_paradigm: str | None = None,
    allowed_paradigms: frozenset[str] | None = None,
) -> bool:
    forms = [getattr(reg.lexicon.get(surface.casefold()), "anaphoric_form", None)
             for surface in surfaces]
    if not (
        bool(forms)
        and all(form is not None and number in form.referent_numbers for form in forms)
        and len({form.paradigm for form in forms if form is not None}) == 1
    ):
        return False
    if required_paradigm is not None and number == "singular":
        return all(
            form is not None and form.paradigm == required_paradigm
            for form in forms
        )
    if allowed_paradigms is not None and number == "singular":
        return all(
            form is not None and form.paradigm in allowed_paradigms
            for form in forms
        )
    return True


def personal_antecedent(unit: Unit, reg: Registry) -> bool:
    """Only a vetted common noun licenses ordinary personal reference on its own."""
    return unit.sense() == "name" or (unit.sense() == "noun" and (
        reg.unit_in_category(unit, "animate") or reg.unit_in_category(unit, "personal_reference_noun")
    ))


def personal_form(unit: Unit, reg: Registry) -> bool:
    return any(reg.unit_in_category(unit, cat) for cat in (
        "animate_pronoun", "singular_animate_object_pronoun",
        "third_person_animate_possessive_determiner", "standalone_possessive_pronoun",
        "reflexive_pronoun",
    ))


def referenced_forms_agree(
    readings, identity, reg: Registry, number: str = 'singular', *,
    additional=(), antecedent: Unit | None = None, personal=False,
) -> bool:
    """Check the explicit forms already linked to one identity, without guessing a name's gender."""
    forms = [unit.surface for reading in readings for unit in reading.units
             if unit.sense() == 'pronoun' and (not personal or personal_form(unit, reg))
             and reference_from_unit(unit) == identity
             and getattr(reg.lexicon.get(unit.surface.casefold()), 'anaphoric_form', None)]
    forms.extend(additional)
    target = _referent(antecedent) if antecedent is not None else None
    allowed = (_noun_allowed_paradigms(target.features.get("lemma") or target.surface.casefold(), reg)
               if target is not None and target.sense() == "noun" else None)
    return not forms or anaphoric_forms_agree(forms, number, reg, allowed_paradigms=allowed)


def _referent(unit: Unit) -> Unit | None:
    seen = set()
    while unit.sense() == "pronoun":
        if id(unit) in seen:
            return None
        seen.add(id(unit))
        unit = next((ob.target for ob in unit.obligations()
                     if ob.need == "refers" and isinstance(ob.target, Unit)), None)
        if unit is None:
            return None
    return unit


def referent_number(unit: Unit) -> str | None:
    target = _referent(unit)
    if target is None:
        return None
    return "singular" if target.sense() == "name" else target.features.get("number")


def compatible_mentions(target: Unit, surfaces, reg: Registry, readings=(), *,
                        personal=False, contextual_role=False) -> bool:
    """Check a proposed link against its antecedent and already established forms.

    The caller supplies only visible readings. A proper name contributes number,
    never a pronoun paradigm. An unresolved pronoun cannot license another link.
    """
    identity = reference_from_unit(target)
    number = referent_number(target)
    if not identity.resolved or number is None:
        return False
    # An already resolved pronoun carries the form licensed at its own
    # mention, which can include a role established only in that clause.
    contextual = target.sense() == "pronoun" or (
        contextual_role and not personal_antecedent(target, reg))
    return referenced_forms_agree(
        readings, identity, reg, number, additional=surfaces, personal=personal,
        antecedent=None if contextual else target,
    )


def possessor_unit(head: Unit, reading) -> Unit | None:
    """Recover the explicit possessor from a merged noun or its linked determiner."""
    uid = head.features.get("owner_ref_uid")
    if uid is None:
        return head.features.get("owner_antecedent")
    return next((u for u in reading.units if u.uid == uid and u.sense() == "pronoun"), None)


def construction_references(rule, slots: dict) -> dict[str, str]:
    """Keep links for realized sources, including all required sources.

    An absent optional clause introduces no pronoun. A present pronoun
    still requires its declared target, even if that target was optional.
    Candidate validation and the document commit use the same links.
    """
    bindings = getattr(rule, "references", {})
    if not bindings or all(source in slots for source in bindings):
        return bindings
    from ..data.schemas import declared_match_tokens

    sequence = rule.match["sentence"]
    optional = declared_match_tokens({i: token.opt for i, token in enumerate(sequence) if token.opt})
    return {source: target for source, target in bindings.items()
            if source in slots or source not in optional}


def project_references(
    bindings: dict[str, str], slots: dict, reg: Registry, *, sentence_index: int | None = None,
) -> dict | None:
    """Return validated copies, or None for absent, unknown or conflicting links."""
    if not bindings:
        return slots
    groups = defaultdict(list)
    for source, target in bindings.items():
        groups[target].append(source)
    projected = dict(slots)
    bound = {}
    mentions = defaultdict(list)
    for target_name, sources in groups.items():
        target = slots.get(target_name.removesuffix(".owner"))
        if target_name.endswith(".owner") and isinstance(target, Unit):
            # Only an explicit possessor supplies an antecedent. A nominal
            # head or a free-standing possessive pronoun is not one.
            target = target.features.get("owner_antecedent")
        if not isinstance(target, Unit):
            return None
        target_ref = reference_from_unit(target)
        if not target_ref.resolved:
            return None
        pronouns = mentions[target_ref]
        if target.sense() == "pronoun":
            pronouns.append(target.surface)
        for source in sources:
            unit = slots.get(source)
            if not isinstance(unit, Unit):
                return None
            current_ref = reference_from_unit(unit)
            if current_ref.resolved and current_ref != target_ref:
                return None
            if unit.sense() != "pronoun":
                if not current_ref.resolved or current_ref != target_ref:
                    return None
                continue
            obligations = unit.obligations()
            if not any(ob.need == "refers" for ob in obligations):
                return None
            # Group bindings or unexplained structural satisfaction cannot be
            # silently overwritten by a singular construction-local identity.
            if any(ob.need == "refers" and ob.met and not isinstance(ob.target, Unit)
                   for ob in obligations):
                return None
            pronouns.append(unit.surface)
            updated = [Obligation(ob.role, ob.need, target=target, optional=ob.optional)
                       if ob.need == "refers" else ob for ob in obligations]
            projected[source] = Unit(unit.uid, unit.words, {**unit.features, "obligations": updated})
            bound[unit.uid] = target_ref
        if pronouns and not compatible_mentions(target, pronouns, reg):
            return None
    # Project the same identity onto nouns governed by a bound possessive.
    for name, unit in slots.items():
        if not isinstance(unit, Unit):
            continue
        owner = bound.get(unit.features.get("owner_ref_uid"))
        if owner is None:
            continue
        old = reference_from_unit(unit).owner
        if unit.features.get("owner_resolved") and old != owner:
            # The exact local placeholder can be refined by this construction.
            # An earlier anchor or another resolved owner still conflicts.
            if old is None or old.utterance_anchor != (sentence_index, unit.features["owner_ref_uid"]):
                return None
        projected[name] = Unit(unit.uid, unit.words, {
            **unit.features, "owner": owner.head, "owner_resolved": True,
            "owner_reference": owner.to_dict(),
        })
    return projected
