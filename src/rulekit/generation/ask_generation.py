"""Deterministic ask surfaces and minimal generated evidence scenarios.

Ask realization reuses the same project-backed token domains as premise
generation. Answerable scenarios search only declarative premise rules and
their emitted field templates; they never read a benchmark item, maintain a
question template, or bypass the ordinary ``solve`` pipeline.
"""

from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
import hashlib
import random
import re
import secrets
from dataclasses import dataclass, field as dataclass_field, replace
from itertools import combinations, islice, product
from typing import Any, Iterable

from .catalog_cache import catalogue_items, with_catalogue
from .. import cache
from ..execution import exhaustive
from ..data.project import Project
from ..data.schemas import AskRule, MatchToken, PatternRule
from ..kernel.engine import analyze, solve
from ..kernel.model import Unit, _jsonable
from ..kernel.patterns import _check_where, interpreted_query, match_ask, match_sequence
from .candidate import (
    AskAvailability,
    AskScenarioCandidate,
    AskScenarioMode,
)
from .constraints import _reference_form_allowed, _rule_blockers
from .fillers import (
    _CACHE_LOCK, _MAX_AVAILABILITY_CACHE_ENTRIES, _expected_indefinite_article, _generation_predicates,
)
from .reviews import (
    ask_review_consumer_counts,
    ask_review_surface_counts,
    ask_review_surface_signature,
    ask_review_target_counts,
    validated_premise_candidates,
    validated_premise_rule_usage_counts,
)
from .sample import (
    GENERATOR_VERSION,
    GenerationError,
    _Filler,
    _domain,
    _binding_key,
    _filler_category_term_contains,
    _filler_in_category,
    _leaf_tokens,
    _load_fixtures,
    _measure_holder_assignment_compatible,
    _selectional_assignment_compatible,
    generate_candidate,
    list_rule_availability,
)

ASK_GENERATOR_VERSION = (
    f"{GENERATOR_VERSION}+g18-reviewed-diversity"
)
_MAX_RANDOM_ANSWERABLE_ASKS = 8
_MAX_RANDOM_VALIDATED_ASKS = 32
_MAX_RANDOM_VALIDATED_SEARCH_ATTEMPTS = 8
_MAX_VALIDATED_PREMISE_POOL = 16
_MAX_VALIDATED_SURFACE_ATTEMPTS = 16
_SCENARIO_PREMISE_ATTEMPTS = 4
_ASK_SCENARIO_MODES: tuple[AskScenarioMode, ...] = (
    "ask_only",
    "answerable",
    "validated_premises",
    "missing_evidence",
)
_PUNCTUATION = frozenset({".", ",", "!", "?", ";", ":"})
_WHOLE_TEMPLATE = re.compile(r"^\{([A-Za-z_][A-Za-z0-9_]*)(?:\.([^}]+))?\}$")
_NON_IDENTITY_QUERY_FIELDS = frozenset(
    {
        "consumer",
        "measure_surface",
        "dimension_measure",
        "sum_measure_variants",
        "reference_time",
        "evidence_reference_time_required",
        "require_entity_owner_evidence",
        "op",
        "polarity",
    }
)


def _query_field_value(query: dict[str, Any], path: str) -> Any:
    """Resolve a declared scalar query path such as ``holders.1``."""

    value: Any = query
    for part in path.split("."):
        if isinstance(value, dict):
            value = value.get(part)
        elif isinstance(value, list) and part.isdigit():
            index = int(part)
            value = value[index] if index < len(value) else None
        else:
            return None
    return value


def _iter_resolution_values(ask: AskRule) -> Iterable[str]:
    mappings = [ask.resolves] if ask.resolves else [
        interpretation.resolves for interpretation in ask.interpretations
    ]
    for mapping in mappings:
        for raw in mapping.values():
            if isinstance(raw, str):
                yield raw
            else:
                yield from raw


def _span_contracts(ask: AskRule) -> dict[str, str]:
    contracts: dict[str, str] = {}
    for raw in _iter_resolution_values(ask):
        match = _WHOLE_TEMPLATE.fullmatch(raw)
        if match is not None and match.group(2) in {
            "name_list",
            "group_members",
        }:
            contracts[match.group(1)] = match.group(2)
    return contracts


def _context_required_blocker(ask: AskRule) -> str:
    if ask.generation.context_strategy == "evidence":
        return "ask requires generated premise evidence; standalone realization is disabled"
    return "ask requires embedding context; standalone realization is disabled"


def _name_list_fillers(project: Project) -> list[_Filler]:
    fixtures = _load_fixtures(project.root)
    if len(fixtures.names) < 2:
        return []
    conjunctions = _domain(
        MatchToken(slot="conjunction", cat="holder_list_conjunction"),
        project.registry,
        fixtures,
    )
    if not conjunctions:
        return []
    fillers: list[_Filler] = []
    maximum = min(4, len(fixtures.names))
    for count in range(2, maximum + 1):
        for names in combinations(fixtures.names, count):
            for conjunction in conjunctions:
                if count == 2:
                    surface = f"{names[0]} {conjunction.surface} {names[1]}"
                else:
                    surface = (
                        ", ".join(names[:-1])
                        + f", {conjunction.surface} {names[-1]}"
                    )
                fillers.append(
                    _Filler(
                        surface=surface,
                        identity="|".join(name.casefold() for name in names),
                        kind="name-list",
                    )
                )
    return fillers


def _sequence_fillers(project: Project, kind: str) -> list[_Filler]:
    """Small complete sequences drawn from the ordinary numeric and conjunction domains."""
    fixtures = _load_fixtures(project.root)
    numbers = _domain(MatchToken(slot="operand", type="number"), project.registry, fixtures)
    values = [n.surface for n in numbers if n.surface.isdecimal()][:8]
    if kind == "components":
        return [_Filler(f"({a}, {b})", f"{a}|{b}", kind=kind) for a, b in product(values, repeat=2)]
    joins = _domain(MatchToken(slot="join", cat="holder_list_conjunction"), project.registry, fixtures)
    return [
        _Filler(f"{a}, {b}, {join.surface} {c}", f"{a}|{b}|{c}", kind=kind)
        for a, b in product(values, repeat=2) if a != b
        for c in (a, values[-1]) for join in joins
    ]


def _ask_token_domain(
    project: Project,
    ask: AskRule,
    token: MatchToken,
    *, witness_only: bool = False,
) -> list[_Filler]:
    def with_property_qualifiers(domain):
        spec = ask.generation.property_bindings
        if spec is not None and token.slot == spec.property and token.cat and not token.qualified:
            # Property names may carry a declared compatible modifier. The
            # reader already preserves those modifiers; offer the same
            # bounded compounds to contract-driven generation.
            qualified = token.model_copy(update={"qualified": True})
            return [*domain, *_ask_token_domain(project, ask, qualified, witness_only=witness_only)]
        return domain

    source = ask.generation.slot_sources.get(token.slot or "")
    if source == "reference_group":
        return [
            _Filler(
                surface=value.title(),
                identity=value,
                number="singular",
                kind="name",
            )
            for value in sorted(set(project.registry.reference_groups.values()))
        ]
    if source == "reference_year":
        return [
            _Filler(
                surface=str(year),
                identity=str(year),
                number="plural" if year != 1 else "singular",
                kind="number",
                value=float(year),
            )
            for year in sorted(
                {
                    year
                    for _, _, year in project.registry.reference
                    if year is not None
                }
            )
        ]
    category = ask.generation.slot_categories.get(token.slot or "")
    if category is not None:
        categories = category if isinstance(category, list) else [category]
        fixtures = _load_fixtures(project.root)
        structural_updates: dict[str, Any] = {"type": None}
        # A generation-only lexical category narrows vocabulary; it must not
        # erase morphology encoded by the reader's broad slot type. Category
        # domains express those same structures as explicit qualifiers.
        if token.type in {"plural", "bare_plural", "generic_plural"}:
            structural_updates["number"] = "plural"
        elif token.type == "counted":
            structural_updates["counted"] = True
        elif token.type == "possessed":
            structural_updates["possessed"] = True
        elif token.type == "qualified":
            structural_updates["qualified"] = True
        domain = [
            filler
            for declared in categories
            for filler in _domain(
                token.model_copy(
                    update={**structural_updates, "cat": declared}
                ),
                project.registry,
                fixtures, witness_only=witness_only,
            )
        ]
        return list(
            {
                (filler.surface, filler.identity, filler.number): filler
                for filler in with_property_qualifiers(domain)
            }.values()
        )
    if token.generation_phrase or token.generation_enumeration:
        return _domain(token, project.registry, _load_fixtures(project.root))
    if token.numeric_sequence:
        return _sequence_fillers(project, token.numeric_sequence)
    if token.span:
        contract = _span_contracts(ask).get(token.slot or "")
        return _name_list_fillers(project) if contract == "name_list" else []
    fixtures = _load_fixtures(project.root)
    domain = _domain(token, project.registry, fixtures, witness_only=witness_only)
    if token.type == "noun" and token.number is None:
        # A matcher noun is identity-based and therefore accepts declared
        # singular or plural surfaces. Premise realization often needs the
        # singular default, but asks such as ``how many NOUN`` expose the
        # missing number constraint unless both declared forms are visible.
        plural_token = token.model_copy(update={"type": "plural"})
        domain = [*domain, *_domain(plural_token, project.registry, fixtures)]
    return list(
        {
            (filler.surface, filler.identity, filler.number): filler
            for filler in with_property_qualifiers(domain)
        }.values()
    )


def _ask_blockers(project: Project, ask: AskRule) -> tuple[str, ...]:
    blockers: list[str] = []
    if ask.generation.context_required:
        blockers.append(_context_required_blocker(ask))
    contracts = _span_contracts(ask)
    if "group_members" in contracts.values() and not ask.resolves.get("require_discourse_group"):
        blockers.append(
            "ask requires an antecedent discourse group; generate it as a "
            "contextual scenario"
        )
    for _, token, _ in _leaf_tokens(ask.match["question"]):
        label = token.slot or repr(token.lit)
        if (token.span and not token.numeric_sequence and not token.generation_phrase
                and not token.generation_enumeration and contracts.get(token.slot or "") != "name_list"):
            blockers.append(
                f"span {label} has no bounded declared ask realizer"
            )
            continue
        try:
            domain = _ask_token_domain(project, ask, token, witness_only=True)
        except GenerationError as exc:
            blockers.append(f"{label}: {exc}")
            continue
        if not domain:
            blockers.append(f"no project-backed ask filler exists for {label}")
    if ask.generation.evidence_rules:
        rule_availability = {
            item.id: item for item in list_rule_availability(project)
        }
        blockers.extend(
            f"declared evidence rule {step.rule!r} is not generatable"
            for step in ask.generation.evidence_rules
            if step.rule not in rule_availability
            or not rule_availability[step.rule].supported
        )
    return tuple(dict.fromkeys(blockers))


def _ask_mode_blockers(
    project: Project,
    ask: AskRule,
    scenario_mode: AskScenarioMode,
    *,
    surface_blockers: tuple[str, ...] | None = None,
    interpretation: str | None = None,
) -> tuple[str, ...]:
    """Return only blockers that apply to one requested scenario mode.

    Independent support remains deliberately stricter than contextual
    support. A generated document may establish a discourse antecedent or
    premise evidence, but ask-only generation must not fabricate either by
    mutating a standalone reading.
    """

    blockers = list(
        _ask_blockers(project, ask) if surface_blockers is None else surface_blockers
    )
    if ask.generation.recognition_only and scenario_mode in {"answerable", "validated_premises"}:
        blockers.append("recognition only: an antecedent selects a separate contextual reader")
    if interpretation is not None:
        if not any(choice.id == interpretation for choice in ask.interpretations):
            blockers.append(f"unknown interpretation {interpretation!r}")
        elif scenario_mode in {"answerable", "validated_premises"} and not any(
            plan.interpretation == interpretation for plan in ask.generation.evidence_plans
        ):
            blockers.append("no evidence plan for the confirmed interpretation")
    elif ask.interpretations and scenario_mode != "ask_only":
        blockers.append("multiple interpretations require clarification before evidence selection")
    contracts = _span_contracts(ask)
    group_blocker = (
        "ask requires an antecedent discourse group; generate it as a "
        "contextual scenario"
    )
    context_blocker = _context_required_blocker(ask)
    if (
        "group_members" in contracts.values()
        and scenario_mode in {"answerable", "validated_premises"}
    ):
        blockers = [blocker for blocker in blockers if blocker != group_blocker]
    strategy = ask.generation.context_strategy
    allowed_context_modes = {
        "evidence": {"answerable", "validated_premises", "missing_evidence"},
        "conditional": {"answerable", "validated_premises"},
    }
    # A linked question may need a participant or a typed source even to
    # select the intended reader. Stripping all steps would lose that reading.
    plan = ask.generation.scenario
    if plan and scenario_mode == "missing_evidence":
        if strategy:
            return tuple(blockers)
        if plan.surface and not plan.steps:
            blockers.append("the generated question already contains its required operands")
    if strategy is not None and scenario_mode in allowed_context_modes[strategy]:
        blockers = [blocker for blocker in blockers if blocker != context_blocker]
    if scenario_mode == "answerable" and ask.generation.evidence_plans:
        rules = {rule.id: rule for rule in project.registry.rules}
        fixtures = _load_fixtures(project.root)
        if not any(
            all(not _rule_blockers(rules[step.rule], project.registry, fixtures)
                for step in plan.steps)
            for plan in ask.generation.evidence_plans if plan.interpretation == interpretation
        ):
            blockers.append("no complete generatable evidence plan")
    return tuple(blockers)


def _ask_filler_satisfies_known_where(
    project: Project,
    ask: AskRule,
    slot: str | None,
    filler: _Filler,
    chosen: dict[str, _Filler],
    *,
    measure_domains=None,
    measure_memo=None,
) -> bool:
    """Prune a filler when an Ask ``where`` predicate is already decidable.

    Ask realization remains ordinary declarative matching: this only avoids
    spending the bounded retry budget on combinations the matcher must reject
    later. Predicates whose other slots are not yet chosen stay undecided.
    """

    if slot is None:
        return True
    reg = project.registry

    def value(name: str) -> _Filler | None:
        return filler if name == slot else chosen.get(name)

    for predicate in _generation_predicates(ask):
        exclusion = predicate.slot_not_category
        if (
            exclusion is not None
            and exclusion.get("slot") == slot
            and _filler_in_category(filler, exclusion["cat"], reg)
        ):
            return False

        if (
            predicate.number_compatible is not None
            and slot in predicate.number_compatible
        ):
            numbers = {
                known.number
                for name in predicate.number_compatible
                if (known := value(name)) is not None
                and known.number in {"singular", "plural"}
            }
            if len(numbers) > 1:
                return False

        if predicate.same_lemma and slot in predicate.same_lemma:
            if any(
                linked.identity != filler.identity
                # A possessive determiner takes its referent from the final
                # discourse read. Its surface lemma cannot decide identity.
                and not any(reg.word_in_category(f.identity, "possessive_determiner")
                            for f in (linked, filler))
                for name in predicate.same_lemma if (linked := value(name)) is not None
            ):
                return False

        owner_match = predicate.owner_matches
        if owner_match is not None:
            owner = value(owner_match.owner)
            possessed = value(owner_match.possessed)
            if (
                owner is not None
                and possessed is not None
                and possessed.owner != owner.identity
            ):
                return False

        if predicate.distinct is not None and slot in predicate.distinct:
            if any(
                other != slot
                and (known := value(other)) is not None
                and known.identity == filler.identity
                for other in predicate.distinct
            ):
                return False

        containment = predicate.category_contains
        if containment is not None:
            collection = value(containment.collection)
            members = [value(name) for name in containment.members]
            if (collection is not None and collection.identity not in reg.category_parents
                    and collection.identity not in reg.category_members):
                return False
            if collection is not None and any(
                member is not None
                and not _filler_category_term_contains(
                    collection, member, reg
                )
                for member in members
            ):
                return False

        if (
            predicate.mutually_exclusive is not None
            and slot in predicate.mutually_exclusive
            and any(
                other != slot and value(other) is not None
                for other in predicate.mutually_exclusive
            )
        ):
            return False

        conditional = predicate.bound_requires_category
        if conditional is not None:
            bound = value(conditional.bound)
            target = value(conditional.slot)
            if (
                bound is not None
                and target is not None
                and (
                    conditional.bound_cat is None
                    or _filler_in_category(bound, conditional.bound_cat, reg)
                )
                and not (
                    conditional.allow_proper_name and target.kind == "name"
                )
                and not _filler_in_category(target, conditional.cat, reg)
            ):
                return False

        compatibility = predicate.attribute_compatible
        if compatibility is not None:
            attribute = value(compatibility.attribute)
            noun = value(compatibility.noun)
            if (
                attribute is not None
                and noun is not None
                and not reg.attribute_applies_to(
                    attribute.identity, noun.identity, when_declared=compatibility.when_declared
                )
            ):
                return False

        measure_compatibility = predicate.measure_holder_compatible
        if (measure_compatibility is not None
                and (slot in measure_compatibility.holders
                     or slot in (measure_compatibility.measure, measure_compatibility.attribute))):
            measure = value(measure_compatibility.measure)
            options = [measure] if measure is not None else (measure_domains or {}).get(measure_compatibility.measure)
            holders = [holder for name in measure_compatibility.holders if (holder := value(name)) is not None]
            if options is not None and holders and not any(
                all(_measure_holder_assignment_compatible(
                    option, holder, value(measure_compatibility.attribute),
                    allow_proper_name=measure_compatibility.allow_proper_name,
                    proper_name_measure_categories=tuple(measure_compatibility.proper_name_measure_categories),
                    when_declared=measure_compatibility.when_declared, reg=reg,
                    memo=measure_memo if measure_memo is not None else {},
                ) for holder in holders)
                for option in options
            ):
                return False

        role_compatibility = predicate.verb_role_compatible
        if role_compatibility is not None:
            verb = value(role_compatibility.verb)
            if verb is not None and _filler_in_category(
                verb, role_compatibility.verb_cat, reg
            ):
                role_category = (
                    role_compatibility.role_cat
                    or role_compatibility.excluded_role_cat
                )
                assert role_category is not None
                for role_name in role_compatibility.roles:
                    role = value(role_name)
                    if role is None:
                        continue
                    in_category = _filler_in_category(role, role_category, reg)
                    if role_compatibility.role_cat is not None and not in_category:
                        return False
                    if (
                        role_compatibility.excluded_role_cat is not None
                        and in_category
                    ):
                        return False

        roles_compatibility = predicate.verb_roles_compatible
        if roles_compatibility is not None:
            verb = value(roles_compatibility.verb)
            if verb is not None:
                assignments = {**chosen, slot: filler}
                if not _selectional_assignment_compatible(
                    verb, assignments, roles_compatibility, reg
                ):
                    return False

        partitive = predicate.partitive_compatible
        if partitive is not None:
            measure = value(partitive.measure)
            substance = value(partitive.substance)
            unit = (measure.qualifier if partitive.use_qualifier else measure.identity) if measure else None
            if measure is not None and substance is None:
                if not any(
                    reg.partitive_applies_to(unit or "", word)
                    for word in reg.partitive_witnesses
                ):
                    return False
                continue
            if substance is not None and measure is None:
                if not any(
                    reg.partitive_applies_to(word, substance.identity)
                    for word in reg.partitive_witnesses
                ):
                    return False
                continue
            if (
                measure is not None
                and substance is not None
                and not reg.partitive_applies_to(
                    unit or "", substance.identity
                )
            ):
                return False

    return True


_ASK_AVAILABILITY_CACHE: OrderedDict[tuple, tuple[AskAvailability, ...]] = OrderedDict()


@with_catalogue
def list_ask_availability(project: Project) -> list[AskAvailability]:
    """Cache surface and contextual support, never reviewed evidence or choices."""
    reg = project.registry
    if (exhaustive.get() or not cache.enabled()
            or getattr(reg, "_disk_revision", None) != reg.fingerprint):
        return _build_ask_availability(project)
    key = reg.fingerprint, _load_fixtures(project.root).cache_key
    with _CACHE_LOCK:
        items = _ASK_AVAILABILITY_CACHE.get(key)
        if items is not None:
            _ASK_AVAILABILITY_CACHE.move_to_end(key)
    if items is None:
        rows = cache.get("ask-availability-v2", key)
        if rows is None:
            items = tuple(_build_ask_availability(project))
            cache.put("ask-availability-v2", key, [item.to_json() for item in items])
        else:
            items = tuple(AskAvailability(
                id=row["id"], consumer=row["consumer"], supported=row["supported"],
                blockers=tuple(row["blockers"]), supported_modes=tuple(row["supported_modes"]),
                interpretations=tuple(row.get("interpretations", ())),
                evidence_strategy=row.get("evidence_strategy"),
                contextual_forms=tuple(row.get("contextual_forms", ())),
                forms=tuple(row.get("forms", ())),
            ) for row in rows)
        with _CACHE_LOCK:
            _ASK_AVAILABILITY_CACHE[key] = items
            _ASK_AVAILABILITY_CACHE.move_to_end(key)
            while len(_ASK_AVAILABILITY_CACHE) > _MAX_AVAILABILITY_CACHE_ENTRIES:
                _ASK_AVAILABILITY_CACHE.popitem(last=False)
    # A frozen row can still contain mutable operation and interpretation metadata.
    return [deepcopy(item) if item.interpretations or item.forms else item for item in items]


def _build_ask_availability(project: Project) -> list[AskAvailability]:

    availability: list[AskAvailability] = []
    for ask in catalogue_items("asks", project.registry.asks):
        if ask.match["question"][0].syntax:
            continue  # These surfaces have compiled operand plans below.
        forms = [(form, _ask_blockers(project, form)) for form in ask.question_forms()]
        def modes(interpretation=None):
            return tuple(
                mode for mode in _ASK_SCENARIO_MODES
                if any(
                    not _ask_mode_blockers(project, form, mode, surface_blockers=blockers,
                                           interpretation=interpretation)
                    for form, blockers in forms
                )
            )

        supported_modes = modes()
        availability.append(
            AskAvailability(
                id=ask.id,
                consumer=(
                    str(ask.resolves.get("consumer"))
                    if ask.resolves.get("consumer") is not None
                    else None
                ),
                supported="ask_only" in supported_modes,
                blockers=() if "ask_only" in supported_modes else forms[0][1],
                supported_modes=supported_modes,
                contextual_forms=tuple(form.question_form for form, _ in forms
                                       if form.generation.context_required),
                evidence_strategy=(
                    "question operands" if ask.generation.scenario and not ask.generation.scenario.steps
                    else "linked premises" if ask.generation.scenario else None
                ),
                interpretations=tuple(
                    {"id": choice.id, "description": choice.description,
                     "supported_modes": list(modes(choice.id))}
                    for choice in ask.interpretations
                ),
            )
        )
    if project.registry.notation:
        from .calculations import ask_availability
        availability.extend(ask_availability(project))
    return availability


def _candidate_ask_forms(
    project: Project, ask: AskRule, mode: AskScenarioMode, locks: dict[str, str], ask_form: str | None,
    interpretation: str | None = None,
) -> list[AskRule]:
    if not ask.alternate_forms and ask_form is None:
        return [ask]
    preferred = {name for name, form in ask.alternate_forms.items() if form.prefer_for_generation}
    forms = sorted(ask.question_forms(), key=lambda form: form.question_form not in preferred)
    candidates = []
    for form in forms:
        if ask_form is not None and form.question_form != ask_form:
            continue
        if _ask_mode_blockers(project, form, mode, interpretation=interpretation):
            continue
        tokens = {token.slot: token for _, token, _ in _leaf_tokens(form.match["question"]) if token.slot}
        plan = form.generation.scenario
        if mode == "validated_premises" and plan and plan.review_bindings:
            # The finite fresh-filler catalogue cannot enumerate reviewed mentions.
            # The planner and ordinary reader check the exact locked surface.
            available = (tokens.keys() & plan.question.keys()) - set(form.generation.omit_slots)
            if locks.keys() <= available:
                candidates.append(form)
            continue
        if all(
            slot in tokens and slot not in form.generation.omit_slots and any(
                value.casefold() in {filler.surface.casefold(), filler.identity.casefold()}
                for filler in _ask_token_domain(project, form, tokens[slot])
            )
            for slot, value in locks.items()
        ):
            candidates.append(form)
    return candidates


def _optional_choices(
    tokens: list[MatchToken],
    rng: random.Random,
    forced_slots: set[str],
    omitted_slots: set[str],
    prefer_omit_slots: set[str],
) -> dict[tuple[int, ...], bool]:
    choices: dict[tuple[int, ...], bool] = {}

    def choose(
        branch: list[MatchToken],
        parent: tuple[int, ...] = (),
    ) -> None:
        for token_no, token in enumerate(branch):
            path = (*parent, token_no)
            if token.opt is None:
                continue
            nested_slots = {
                child.slot
                for _, child, _ in _leaf_tokens(token.opt)
                if child.slot is not None
            }
            if nested_slots & omitted_slots:
                include = False
            elif nested_slots & forced_slots:
                include = True
            elif token.generation_include:
                include = True
            elif token.generation_omit or any(child.slot in prefer_omit_slots for child in token.opt):
                include = False
            else:
                include = bool(rng.randrange(2))
            choices[path] = include
            if include:
                choose(token.opt, path)

    choose(tokens)
    return choices


def _property_generation_plan(project, ask, rng, locked_bindings):
    """Constrain surface generation from the same compiled property contracts."""
    spec = ask.generation.property_bindings
    if spec is None:
        return ask, locked_bindings
    tokens = {token.slot: token for _, token, _ in _leaf_tokens(ask.match["question"]) if token.slot}
    def domain(slot):
        result = _ask_token_domain(project, ask, tokens[slot])
        lock = locked_bindings.get(slot)
        if lock is not None:
            result = [f for f in result if lock.casefold() in (f.surface.casefold(), f.identity.casefold())]
        return result
    subjects = domain(spec.subject)
    quantities = domain(spec.property)
    def property_key(quantity):
        return " ".join(part for part in (quantity.qualifier, quantity.identity) if part)
    candidates = [(subject, quantity) for subject in subjects for quantity in quantities
                  if project.registry.derived_attribute(subject.identity, property_key(quantity)) is not None]
    rng.shuffle(candidates)
    for subject, quantity in candidates:
        # A premise-backed property ask still requires a licensed pair.
        # Its operands belong to the separate reader and have no ask slots.
        roles = (() if not spec.parameters and ask.resolves.get("from_premises") == "true"
                 else project.registry.property_inputs(subject.identity, property_key(quantity)))
        if len(roles) > len(spec.parameters):
            continue
        locks = {**locked_bindings, spec.subject: subject.surface, spec.property: quantity.surface}
        omitted = set(ask.generation.omit_slots)
        remaining = set(roles)
        valid = True
        for index, parameter in enumerate(spec.parameters):
            if index >= len(roles):
                if parameter.slot in locked_bindings:
                    valid = False
                    break
                omitted.add(parameter.slot)
                continue
            options = [(f, getattr(f, parameter.component)) for f in domain(parameter.slot)]
            options = [(f, role) for f, role in options if role in remaining]
            if not options:
                valid = False
                break
            filler, role = options[rng.randrange(len(options))]
            locks[parameter.slot] = filler.surface
            remaining.remove(role)
        if valid:
            generation = ask.generation.model_copy(update={"omit_slots": sorted(omitted)})
            return ask.model_copy(update={"generation": generation}), locks
    raise GenerationError("no property contract satisfies the requested generation bindings")


def _realize_ask(
    project: Project,
    ask: AskRule,
    rng: random.Random,
    locked_bindings: dict[str, str],
    *,
    with_evidence: bool = False,
) -> tuple[str, dict[str, str]]:
    ask, locked_bindings = _property_generation_plan(project, ask, rng, locked_bindings)
    sequence = ask.match["question"]
    declared_slots = {
        token.slot
        for _, token, _ in _leaf_tokens(sequence)
        if token.slot is not None
    }
    unknown = set(locked_bindings) - declared_slots
    if unknown:
        raise GenerationError(
            "ask bindings name unknown slots: " + ", ".join(sorted(unknown))
        )
    omitted_slots = set(ask.generation.omit_slots)
    locked_omitted = set(locked_bindings) & omitted_slots
    if locked_omitted:
        raise GenerationError(
            "ask bindings lock generation-omitted slots: "
            + ", ".join(sorted(locked_omitted))
        )
    forced = set(locked_bindings)
    if with_evidence:
        forced.update(slot for slot, field in _span_contracts(ask).items() if field == "group_members")
    optionals = _optional_choices(
        sequence,
        rng,
        forced,
        omitted_slots,
        set(ask.generation.prefer_omit_slots),
    )
    # A holder may precede its unit. Keep one compatible future unit available
    # for all chosen holders instead of relying on repeated random retries.
    measures = {p.measure_holder_compatible.measure for p in ask.where if p.measure_holder_compatible}
    measure_domains = {
        token.slot: _ask_token_domain(project, ask, token)
        for _, token, parents in _leaf_tokens(sequence)
        if token.slot in measures and all(optionals.get(parent) for parent in parents)
    }
    measure_memo = {}
    chosen: dict[str, _Filler] = {}
    surfaces: list[str] = []
    previous_filler: _Filler | None = None

    def realize(
        tokens: list[MatchToken],
        parent: tuple[int, ...] = (),
    ) -> None:
        nonlocal previous_filler
        for token_no, token in enumerate(tokens):
            path = (*parent, token_no)
            if token.opt is not None:
                if optionals.get(path, False):
                    realize(token.opt, path)
                continue
            if token.slot is not None and token.slot in chosen:
                domain = [chosen[token.slot]]
            else:
                domain = _ask_token_domain(project, ask, token)
            if (
                token.possessed
                and previous_filler is not None
                and project.registry.word_in_category(
                    previous_filler.identity, "possessive_determiner"
                )
            ):
                bare_token = token.model_copy(update={"possessed": False})
                domain = [
                    replace(
                        candidate,
                        owner=previous_filler.identity,
                        reference_form="bare",
                    )
                    for candidate in _ask_token_domain(project, ask, bare_token)
                    if candidate.kind == "noun"
                ]
            # A generated possessive determiner supplies the following noun's
            # definiteness itself. Keep only the bare common-noun rendering;
            # otherwise an optional branch can realize "his the book". Names
            # are also excluded here because a possessive + proper-name shape
            # needs an appositive contract rather than this ordinary NP slot.
            possessive = previous_filler is not None and project.registry.word_in_category(
                previous_filler.identity, "possessive_determiner"
            )
            domain = [
                filler for filler in domain
                if (not token.referential or not possessive or filler.reference_form == "bare")
                and _reference_form_allowed(token, filler, project.registry, possessive=possessive)
            ]
            domain = [
                candidate
                for candidate in domain
                if _ask_filler_satisfies_known_where(
                    project,
                    ask,
                    token.slot,
                    candidate,
                    chosen, measure_domains=measure_domains, measure_memo=measure_memo,
                )
            ]
            locked = locked_bindings.get(token.slot or "")
            if locked is not None:
                folded = locked.casefold()
                surface_matches = [
                    filler
                    for filler in domain
                    if filler.surface.casefold() == folded
                ]
                domain = surface_matches or [
                    filler
                    for filler in domain
                    if filler.identity.casefold() == folded
                ]
            if not domain:
                raise GenerationError(
                    f"ask constraints left no filler for {token.slot or token.lit!r}"
                )
            filler = domain[rng.randrange(len(domain))]
            spec = ask.generation.property_bindings
            if spec is not None and any(p.slot == token.slot and p.component == "qualifier" for p in spec.parameters):
                if filler.value is not None and filler.qualifier:
                    noun = (filler.identity if filler.value == 1 else
                            project.registry.singular_to_plural.get(filler.identity, filler.identity))
                    filler = replace(filler, surface=f"{filler.qualifier} {filler.value:g} {noun}")
            if token.slot is not None:
                chosen[token.slot] = filler
            # A mixed alternation can also license non-articles. Adjust
            # pronunciation only when the selected surface is an article.
            if token_no and isinstance(options := tokens[token_no - 1].lit, list) and (
                project.registry.word_in_category(surfaces[-1], "indefinite_article")
            ):
                article = _expected_indefinite_article(filler, project.registry)
                if article in options:
                    surfaces[-1] = article
            surfaces.append(filler.surface)
            previous_filler = filler

    realize(sequence)
    question = " ".join(surfaces)
    # English clitics attach to the preceding word. The analyzer keeps them
    # as independent units for matching, but generated surface text should
    # still render the contraction rather than exposing tokenizer spacing.
    question = re.sub(r"\s+('s)\b", r"\1", question)
    question = re.sub(r"\s+([,.;:!?])", r"\1", question)
    if question and question[-1] not in _PUNCTUATION:
        question += "?"
    if question:
        question = question[0].upper() + question[1:]
    return question, {
        name: filler.surface for name, filler in sorted(chosen.items())
    }


def _match_bindings(match) -> dict[str, str]:
    bindings: dict[str, str] = {}
    for name, value in sorted(match.slots.items()):
        if isinstance(value, Unit):
            bindings[name] = value.surface
        else:
            bindings[name] = " ".join(unit.surface for unit in value)
    return bindings


def _json_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return _jsonable(value)


def _answer_json(answer) -> tuple[dict[str, Any], str]:
    from ..kernel.answer import assumption_records
    from .proof_checks import proof_record

    clarification = answer.clarification
    clarification_json = None
    shape = answer.kind
    if clarification is not None:
        if clarification.selected is None:
            shape = "clarification"
        clarification_json = {
            "prompt": clarification.prompt,
            "selected": clarification.selected,
            "options": [
                {
                    "id": option.id,
                    "label": option.label,
                    "description": option.description,
                }
                for option in clarification.options
            ],
        }
    return (
        {
            "kind": answer.kind,
            "value": _json_value(answer.value),
            **({"proof": proof_record(answer)}
               if answer.proof and answer.proof.query.kind == "quantitative-projection" else {}),
            **({"exact_value": answer.exact_value} if answer.exact_value else {}),
            **({"symbolic": answer.symbolic.public()} if answer.symbolic else {}),
            **({"structured": _json_value(answer.structured)} if answer.structured is not None else {}),
            **({"operation": answer.calculation_operation} if answer.calculation_operation else {}),
            "reason": answer.reason,
            "committed": answer.committed,
            "clarification": clarification_json,
            "assumptions": assumption_records(answer),
        },
        shape,
    )


def _match_generated_ask(
    project: Project,
    ask: AskRule,
    question: str,
    *,
    scenario_mode: AskScenarioMode,
    reference_year: int | None = None,
    interpretation: str | None = None,
):
    """Match a realized ask, provisionally seeding only group discovery.

    A discourse-group ask cannot resolve its ``{slot.group_members}``
    template until it appears after real premises. For search planning only,
    bind two project-declared fixture names to that exact matched group slot.
    The returned scenario is still accepted solely after ``solve`` rebuilds
    the group from its generated document and the target ask wins normally.
    """

    # A grammatical match alone cannot certify an independent question.
    # Run segmentation, discourse resolution and evidence-aware selection
    # before ranking candidates. Never try to repair the reader's bindings.
    plan = ask.generation.scenario
    if (ask.generation.standalone or plan and plan.surface) and scenario_mode in {"ask_only", "missing_evidence"}:
        result = solve(question, project.registry, tracing=False, retain_ask=True,
                       reference_year=reference_year, interpretation=interpretation)
        if result.question is None or result.question.deficiencies() or result.question_status()["unresolved_references"]:
            return None
        hit = result.matched_ask(project.registry)
        if hit and hit[0].id == ask.id and not _check_where(
            ask, hit[2].slots, result.question, project.registry, predicates=ask.generation.where,
        ):
            return None
        return hit

    reading = analyze(question, project.registry, tracing=True)
    matched = match_ask(reading, project.registry)
    # Local participants and possessives may only resolve during the
    # document pass. Never insert an antecedent to make a surface win.
    if any(predicate.owner_matches for predicate in ask.where):
        result = solve(question, project.registry)
        if result.question is not None:
            matched = match_ask(result.question, project.registry, store=result.store)
    contracts = _span_contracts(ask)
    if (
        (matched is not None and (matched[0].id, matched[0].question_form) == (ask.id, ask.question_form)
         and not (matched[1].get("require_discourse_group") and not matched[1].get("holders")))
        or "group_members" not in contracts.values()
        or scenario_mode not in {"answerable", "validated_premises"}
    ):
        return matched
    provisional = match_sequence(
        reading,
        ask.match["question"],
        project.registry,
    )
    if provisional is None or not _check_where(
        ask,
        provisional.slots,
        reading,
        project.registry,
    ):
        return None
    fixtures = _load_fixtures(project.root)
    if len(fixtures.names) < 2:
        return None
    members = tuple(name.casefold() for name in fixtures.names[:2])
    for slot, contract in contracts.items():
        if contract != "group_members":
            continue
        unit = provisional.slots.get(slot)
        if not isinstance(unit, Unit):
            return None
        reading.record(
            "generation-provisional-group",
            unit,
            {"referent_group": members},
            "seed an exact group only to plan generated antecedent evidence",
        )
    return match_ask(reading, project.registry)


def _generate_ask_surface(
    project: Project,
    ask: AskRule,
    *,
    seed: int,
    locked_bindings: dict[str, str],
    max_attempts: int,
    scenario_mode: AskScenarioMode,
    reviewed_surfaces: dict[str, int],
    interpretation: str | None = None,
    reference_year: int | None = None,
) -> tuple[str, dict[str, str], dict[str, str], dict[str, Any], int]:
    blockers = _ask_mode_blockers(project, ask, scenario_mode, interpretation=interpretation)
    if blockers:
        raise GenerationError(f"{ask.id} is blocked: {'; '.join(blockers)}")
    rng = random.Random(seed)
    last_error: str | None = None
    best: (
        tuple[str, dict[str, str], dict[str, str], dict[str, Any], int]
        | None
    ) = None
    best_count: int | None = None
    has_reviewed_surfaces = bool(reviewed_surfaces)
    for attempt in range(1, max_attempts + 1):
        try:
            plan = ask.generation.scenario
            surface = ask.generation.standalone or (plan if plan and plan.surface else None)
            if surface and not locked_bindings and scenario_mode in {"ask_only", "missing_evidence"}:
                from .scenario import _assign, question_surface
                values = _assign(surface, _load_fixtures(project.root), rng, {})
                question, requested = question_surface(ask, surface, values, project.registry)
            else:
                question, requested = _realize_ask(
                    project, ask, rng, locked_bindings,
                    with_evidence=scenario_mode in {"answerable", "validated_premises"},
                )
        except GenerationError as exc:
            last_error = str(exc)
            continue
        matched = _match_generated_ask(
            project,
            ask,
            question,
            scenario_mode=scenario_mode,
            reference_year=reference_year,
            interpretation=interpretation,
        )
        if matched is None:
            last_error = "no declared ask matched the realized surface"
            continue
        actual_ask, query, match = matched
        if (actual_ask.id, actual_ask.question_form) != (ask.id, ask.question_form):
            last_error = f"{actual_ask.id} won the ask specificity tie"
            continue
        if (
            ask.generation.requires_committed_answer
            and not solve(question, project.registry, interpretation=interpretation).answer.committed
        ):
            last_error = "generated data-backed ask has no supported answer"
            continue
        candidate = (
            question,
            requested,
            _match_bindings(match),
            _json_value(query),
            attempt,
        )
        if not has_reviewed_surfaces:
            return candidate
        selected_query = interpreted_query(query, interpretation)
        signature = ask_review_surface_signature(
            interpretation=interpretation,
            target_ask=ask.id,
            scenario_mode=scenario_mode,
            consumer=(
                str(selected_query["consumer"])
                if selected_query.get("consumer") is not None
                else None
            ),
            query_fields=list(selected_query.keys()),
            binding_fields=list(requested.keys()),
        )
        count = reviewed_surfaces.get(signature, 0)
        if best_count is None or count < best_count:
            best, best_count = candidate, count
        if count == 0:
            return candidate
        if attempt >= 4 and best is not None:
            return best
    if best is not None:
        return best
    raise GenerationError(
        f"{ask.id} could not realize an exact ask after {max_attempts} "
        f"deterministic attempts: {last_error or 'no viable surface'}"
    )


def _query_identity_values(query: dict[str, Any]) -> dict[str, tuple[str, ...]]:
    values: dict[str, tuple[str, ...]] = {}
    for field, raw in query.items():
        if field in _NON_IDENTITY_QUERY_FIELDS:
            continue
        if isinstance(raw, (str, int, float)) and str(raw).strip():
            values[field] = (str(raw),)
        elif isinstance(raw, list) and raw and all(
            isinstance(item, (str, int, float)) and str(item).strip() for item in raw
        ):
            values[field] = tuple(str(item) for item in raw)
    entity_values = tuple(
        dict.fromkeys(
            item
            for field in ("entities", "holders", "candidates")
            for item in values.get(field, ())
        )
    )
    if entity_values:
        values.setdefault("entity", entity_values)
    return values


def _emit_lock_variants(
    rule: PatternRule,
    query: dict[str, Any],
    project: Project | None = None,
) -> list[tuple[int, dict[str, str]]]:
    """Invert exact emit templates into premise slot identity locks.

    Only whole-slot templates can be inverted. Expressions and attributes
    stay unconstrained. Identity locks let a normalized query measure such as
    ``pencil`` select any compatible counted surface such as ``3 pencils``;
    the premise realizer still owns number, morphology, and value selection.
    The ordinary solver decides whether the resulting facts are sufficient.
    """

    query_values = _query_identity_values(query)
    variants: list[tuple[int, dict[str, str]]] = []
    tokens = {t.slot: t for _, t, _ in _leaf_tokens(rule.match["sentence"]) if t.slot}
    for emit in rule.emits:
        emit_values = dict(query_values)
        if emit.fact == "quantity":
            for attribute in ("owner", "qualifier"):
                if query_values.get(f"entity_{attribute}"):
                    emit_values[attribute] = query_values[f"entity_{attribute}"]
        options: list[list[tuple[str, str] | None]] = []
        score = 0
        for field, raw in emit.fields.items():
            expected = emit_values.get(field)
            if expected is None:
                continue
            if isinstance(raw, str) and (match := _WHOLE_TEMPLATE.fullmatch(raw)):
                if match.group(2) is None:
                    slot = match.group(1)
                    token = tokens.get(slot)
                    if token and project:
                        reg = project.registry
                        # A category can guide a slot without being a lexical
                        # identity. A missing field never binds an empty word.
                        if field == "measure" and all(
                            v in reg.category_parents and v not in reg.lexicon for v in expected
                        ):
                            continue
                        if token.cat and token.counted and not token.type:
                            expected = tuple(v for v in expected if reg.word_in_category(v, token.cat))
                    options.append([(slot, value) for value in expected])
                    score += 1
                elif match.group(2) in {"owner", "qualifier", "label", "qualified"}:
                    # Exact feature constraints are realized from ordinary
                    # filler metadata below, not guessed from a head lemma.
                    score += 1
                continue
            if isinstance(raw, (str, int, float, bool)) and any(
                str(raw).casefold() == value.casefold() for value in expected
            ):
                options.append([None])
                score += 1
        if not options:
            variants.append((score, {}))
            continue
        for combination in product(*options):
            locks: dict[str, str] = {}
            consistent = True
            for item in combination:
                if item is None:
                    continue
                slot, value = item
                previous = locks.get(slot)
                if previous is not None and previous.casefold() != value.casefold():
                    consistent = False
                    break
                locks[slot] = value
            if consistent:
                variants.append((score, locks))
    if not rule.emits:
        variants.append((0, {}))
    unique: dict[tuple[tuple[str, str], ...], int] = {}
    for score, locks in variants:
        key = tuple(sorted(locks.items()))
        unique[key] = max(score, unique.get(key, -1))
    return sorted(
        ((score, dict(key)) for key, score in unique.items()),
        key=lambda item: (-item[0], tuple(sorted(item[1].items()))),
    )


def _emit_feature_surface_locks(
    project: Project,
    rule: PatternRule,
    query: dict[str, Any],
    identities: dict[str, str],
    rng: random.Random,
) -> dict[str, str]:
    """Invert declared quantity scope attributes into ordinary surface locks.

    An entity identity alone deliberately leaves its owner/qualifier open.
    Where the ask and emission both name those attributes, constrain them
    together before realization rather than hoping a random owner matches.
    """
    requirements: dict[str, dict[str, str]] = {}
    qualified_fields = set()
    for emit in rule.emits:
        for field, raw in emit.fields.items():
            expected = query.get(field)
            matched = _WHOLE_TEMPLATE.fullmatch(raw) if isinstance(raw, str) else None
            if (isinstance(expected, str) and expected and field not in qualified_fields
                    and matched is not None and matched.group(2) == "qualified"):
                # One query operand needs one matching fact, not every
                # differently qualified part emitted by a partition rule.
                requirements.setdefault(matched.group(1), {})["qualified"] = expected.casefold()
                qualified_fields.add(field)
        if emit.fact != "quantity":
            continue
        perspective = query.get("evidence_temporal_perspective")
        tense_slot = _WHOLE_TEMPLATE.fullmatch(emit.temporal_perspective or "")
        # A measure can be a constant or the identity of a counted slot.
        measure = emit.fields.get("measure")
        measure_slot = _WHOLE_TEMPLATE.fullmatch(measure) if isinstance(measure, str) else None
        if measure_slot and measure_slot.group(2) is None:
            measure = identities.get(measure_slot.group(1))
        if (isinstance(perspective, str) and tense_slot and tense_slot.group(2) == "surface"
                and measure is not None and measure == query.get("measure")):
            requirements.setdefault(tense_slot.group(1), {})["surface"] = perspective.casefold()
        entity_template = emit.fields.get("entity")
        entity_match = (
            _WHOLE_TEMPLATE.fullmatch(entity_template)
            if isinstance(entity_template, str) else None
        )
        if entity_match is None or entity_match.group(2) is not None:
            continue
        slot = entity_match.group(1)
        for attribute in ("owner", "qualifier"):
            expected = query.get(f"entity_{attribute}")
            if expected and emit.fields.get(attribute) == f"{{{slot}.{attribute}}}":
                requirements.setdefault(slot, {})[attribute] = str(expected).casefold()
    locked: dict[str, str] = {}
    fixtures = _load_fixtures(project.root)
    for slot, attributes in requirements.items():
        token = next(
            token for _, token, _ in _leaf_tokens(rule.match["sentence"])
            if token.slot == slot
        )
        domain = [
            filler for filler in _domain(token, project.registry, fixtures)
            if (slot not in identities or filler.identity == identities[slot])
            and all(
                ((f"{filler.qualifier} {filler.identity}" if filler.qualifier else filler.identity)
                 if attr == "qualified" else getattr(filler, attr, None)) == value
                for attr, value in attributes.items()
            )
        ]
        if not domain:
            raise GenerationError(
                f"no premise filler preserves the requested scope of {slot!r}"
            )
        locked[slot] = rng.choice(domain).surface
    return locked


def _compose_scenario_text(
    premises: list[dict[str, Any]],
    question: str,
    *,
    conditional_embedding: bool = False,
) -> str:
    for row in premises:
        if position := row.get("attachment"):
            clause = row["clause"]
            if position == "leading":
                question = f"If {clause}, {question[0].lower()}{question[1:]}"
            else:
                connector = " " if position == "relative" else " if "
                question = question.rstrip("?.") + connector + clause + question[-1]
    premise_texts = [
        str(premise.get("text") or premise["sentence"]).strip()
        for premise in premises if not premise.get("attachment")
    ]
    if not conditional_embedding or not premise_texts:
        return " ".join([*premise_texts, question])
    # The embedded order belongs after a subordinate introducer. Use the last
    # ordinary generated premise as that clause and leave any earlier evidence
    # as ordinary sentences. Contextual multi-sentence premise candidates are
    # intentionally ineligible here: embedding only their final surface would
    # detach the context that made them valid.
    embedded = premises[-1]
    if embedded.get("context_before") or embedded.get("context_after"):
        raise GenerationError(
            "conditional ask embedding needs an independent premise candidate"
        )
    clause = str(embedded["sentence"]).strip().rstrip(".?!")
    for article in ("The ", "A ", "An "):
        if clause.startswith(article):
            clause = article.lower() + clause[len(article) :]
            break
    tail = question[0].lower() + question[1:] if question else question
    return " ".join([*premise_texts[:-1], f"If {clause}, {tail}"])


def _solve_text(
    project: Project,
    premises: list[dict[str, Any]],
    question: str,
    *,
    conditional_embedding: bool = False,
    reference_year: int | None = None,
    interpretation: str | None = None,
):
    text = _compose_scenario_text(
        premises,
        question,
        conditional_embedding=conditional_embedding,
    )
    return text, solve(
        text,
        project.registry,
        reference_year=reference_year,
        interpretation=interpretation,
    )


def _try_solve_text(
    project: Project,
    premises: list[dict[str, Any]],
    question: str,
    *,
    conditional_embedding: bool = False,
    reference_year: int | None = None,
    interpretation: str | None = None,
):
    """Treat a pathological generated combination as a failed search branch."""

    # Reviewed and freshly generated premises share this path. Evidence
    # already owned by a question cannot be exported to a second ask.
    if any((fact.get("scope") or {}).get("assumption")
           for premise in premises for fact in premise.get("facts", ())):
        return None
    try:
        return _solve_text(
            project,
            premises,
            question,
            conditional_embedding=conditional_embedding,
            reference_year=reference_year,
            interpretation=interpretation,
        )
    except ArithmeticError:
        return None
    except RuntimeError as exc:
        if not str(exc).startswith("saturation did not reach a fixpoint"):
            raise
        return None


def _commitment(project, result):
    """Compare answers in discourse coordinates, even after reindexing a document."""
    from ..kernel.reference_identity import reference_from_unit

    if not result.answer.committed:
        return None
    hit = result.matched_ask(project.registry)
    if not hit:
        return None
    ask, query, _ = hit
    readings = [*result.premises, result.question]
    sources = {r.sentence_index: (r.text, r.assumption) for r in readings}

    def local(value, key=""):
        if isinstance(value, dict):
            return {k: local(v, k) for k, v in value.items()}
        if isinstance(value, (tuple, list)):
            return tuple(local(v, key) for v in value)
        if isinstance(value, int) and (key in {"question", "sentence", "sentences"}
                                      or key.endswith("_sentence")):
            return sources.get(value, value)
        return value

    refs = [(reference_from_unit(u), u.features.get("referent_group"),
             u.features.get("referent_measure")) for u in result.question.iter_units()]
    answer = result.answer
    assumptions = [(a.id, a.origin, a.policy, local(a.sentences, "sentences"),
                    local(a.scope.model_dump()) if a.scope else None) for a in answer.assumptions]
    return (ask.id, ask.question_form, _json_value(query), refs, answer.kind,
            answer.value, answer.exact_value, answer.structured, answer.symbolic, answer.clarification, assumptions)


def _keeps_target(project, ask, result):
    hit = result.matched_ask(project.registry)
    return (result.answer.committed and hit is not None
            and (hit[0].id, hit[0].question_form) == (ask.id, ask.question_form))


def _minimal_committed_premises(
    project: Project,
    premises: list[dict[str, Any]],
    question: str,
    *,
    conditional_embedding: bool = False,
    reference_year: int | None = None,
    interpretation: str | None = None,
    solved=None,
) -> tuple[list[dict[str, Any]], Any, str]:
    """Remove only evidence dispensable for this same scoped commitment."""
    selected = list(premises)
    options = dict(conditional_embedding=conditional_embedding, reference_year=reference_year,
                   interpretation=interpretation)
    text, result = solved or _solve_text(project, selected, question, **options)
    target = _commitment(project, result)
    while selected and target is not None:
        for index in range(len(selected)):
            trial = selected[:index] + selected[index + 1:]
            reduced = _try_solve_text(project, trial, question, **options)
            if reduced and _commitment(project, reduced[1]) == target:
                selected = trial
                text, result = reduced
                break
        else:
            break
    return selected, result, text


def _premise_set_is_minimal(project, premises, question, *, result=None, **options) -> bool:
    if not premises:
        return True
    if result is None:
        _, result = _solve_text(project, premises, question, **options)
    target = _commitment(project, result)
    return target is not None and all(
        not (trial := _try_solve_text(project, premises[:i] + premises[i+1:], question, **options))
        or _commitment(project, trial[1]) != target for i in range(len(premises))
    )


@dataclass
class _SearchBudget:
    """One share of a request's speculative checks. Failures also spend it."""

    limit: int
    used: int = 0
    failures: dict[tuple, int] = dataclass_field(default_factory=dict)

    def reject(self, stage, reason, rules=()):
        # Aggregate repeated draws. Diagnostics never influence selection.
        key = (stage, tuple(rules), str(reason)[:350])
        if key in self.failures or len(self.failures) < 48:
            self.failures[key] = self.failures.get(key, 0) + 1

    def report(self, ask):
        return dict(ask=ask.id, form=ask.question_form, used=self.used, limit=self.limit,
                    exhausted=self.used >= self.limit, failures=[
                        dict(stage=stage, rules=list(rules), reason=reason, count=count)
                        for (stage, rules, reason), count in self.failures.items()
                    ])

    def rejected_read(self, project, ask, solved, rows):
        sources = [row.get("target_rule", "") for row in rows]
        if solved is None:
            self.reject("solver", "no stable reading", sources)
            return True
        result = solved[1]
        if _keeps_target(project, ask, result):
            return False
        hit = result.matched_ask(project.registry) if result.question else None
        if hit and (hit[0].id, hit[0].question_form) != (ask.id, ask.question_form):
            self.reject("masking", f"selected {hit[0].id} ({hit[0].question_form})", sources)
        else:
            self.reject("evidence" if hit else "unresolved ask", result.answer.reason, sources)
        return True

    def spend(self) -> None:
        if self.used >= self.limit:
            raise GenerationError("evidence search budget exhausted")
        self.used += 1


def _answerable_frontier(ordered: list[AskRule], *, planned_ids=()) -> list[AskRule]:
    """Try the least reviewed first, alternating with declared evidence families.

    Standalone surface support says nothing about whether a small evidence
    set exists. A long run of open-ended asks must not crowd out every
    constructive plan. Both queues keep the same seeded review ordering.
    """
    planned = (ask for ask in ordered if ask.generation.evidence_plans or ask.generation.evidence_rules
               or ask.generation.scenario or ask.id in planned_ids)
    selected: dict[str, AskRule] = {}
    for ask in ordered:
        if ask.id in selected:
            continue
        selected[ask.id] = ask
        if len(selected) == _MAX_RANDOM_ANSWERABLE_ASKS:
            break
        fallback = next((item for item in planned if item.id not in selected), None)
        if fallback:
            selected[fallback.id] = fallback
        if len(selected) == _MAX_RANDOM_ANSWERABLE_ASKS:
            break
    return list(selected.values())


def _aligned_scenario(
    project, ask, mode, locks, rng, max_attempts, budget, reviewed_surfaces, reference_year, interpretation,
):
    """Join actual premise bindings before rendering the standalone question.

    The same plan runs forward from generated facts or from replay-valid
    premises. No textual template, story-specific identifier or predicted
    answer participates in solving. Each retained premise must be necessary.
    """
    registry = project.registry
    fixtures = _load_fixtures(project.root)
    premises = {r.id: r for r in registry.rules}
    question_slots = {t.slot: t for _, t, _ in _leaf_tokens(ask.match["question"]) if t.slot}
    if locks.keys() - question_slots.keys():
        raise GenerationError(f"{ask.id}: unknown question slot in locked bindings")
    plans = [
        plan for plan in ask.generation.evidence_plans
        if plan.interpretation == interpretation and all(locks.get(k, v).casefold() == v.casefold() for k, v in plan.question.items())
    ]
    if not plans:
        raise GenerationError(f"{ask.id}: no evidence plan matches the locked question")
    rng.shuffle(plans)
    reviewed = mode == "validated_premises"

    def candidates():
        if reviewed:
            pool = validated_premise_candidates(
                project, preserve_bindings_for=frozenset(s.rule for p in plans for s in p.steps),
            )
            for plan in plans:
                groups = [
                    [row for row in pool if row["target_rule"] == step.rule][:_MAX_VALIDATED_PREMISE_POOL]
                    for step in plan.steps
                ]
                for rows in product(*groups):
                    if len({r["validated_review_id"] for r in rows}) == len(rows):
                        yield plan, rows
        else:
            for index in range(budget.limit):
                plan = plans[index % len(plans)]
                yield plan, [None] * len(plan.steps)

    def surface(token, value):
        # The ordinary reader may have skipped an article or absorbed
        # terminal punctuation. Compare complete normalized content.
        domain = _domain(token, registry, fixtures)
        for choice in domain:
            if choice.surface.casefold() == value.casefold():
                return choice.surface
        key = _binding_key(value, registry)
        for choice in domain:
            if key and _binding_key(choice.surface, registry) == key:
                return choice.surface
        raise GenerationError(f"no compatible realization for {token.slot!r}")

    for attempt, (plan, rows) in enumerate(islice(candidates(), budget.limit), 1):
        budget.spend()
        values = {**plan.question, **locks}
        group = []
        try:
            for step, row in zip(plan.steps, rows, strict=True):
                if row is None:
                    tokens = {t.slot: t for _, t, _ in _leaf_tokens(premises[step.rule].match["sentence"])}
                    bound = {slot: surface(tokens[slot], values[key])
                             for slot, key in step.bindings.items() if key in values}
                    row = generate_candidate(
                        project, rule_id=step.rule, seed=rng.getrandbits(63),
                        locked_bindings=bound, max_attempts=max_attempts,
                    ).to_json()
                if (row["target_status"] != "matched" or not row["clean_reading"]
                        or row["grammar_deficiencies"]):
                    raise GenerationError("the supporting premise did not read cleanly")
                for slot, key in step.bindings.items():
                    raw = row["target_bindings"].get(slot)
                    if not raw or (key in values and
                                   _binding_key(raw, registry) != _binding_key(values[key], registry)):
                        raise GenerationError("supporting roles do not agree")
                    values[key] = raw
                group.append(row)
            question_locks = {name: surface(question_slots[name], value)
                              for name, value in values.items() if name in question_slots}
            question, requested, actual, query, attempts = _generate_ask_surface(
                project, ask, seed=rng.getrandbits(63), locked_bindings=question_locks,
                max_attempts=max_attempts, scenario_mode=mode, reviewed_surfaces=reviewed_surfaces,
                interpretation=interpretation,
            )
        except GenerationError as exc:
            budget.reject("alignment", exc, [step.rule for step in plan.steps])
            continue
        solved = _try_solve_text(project, group, question, reference_year=reference_year,
                                 interpretation=interpretation)
        if budget.rejected_read(project, ask, solved, group):
            continue
        text, result = solved
        hit = match_ask(result.question, registry, store=result.store)
        if (not hit or hit[0].id != ask.id or hit[0].question_form != ask.question_form
                or _json_value(hit[1]) != query or result.question.deficiencies()
                or not _premise_set_is_minimal(project, group, question, result=result, reference_year=reference_year,
                                              interpretation=interpretation)):
            continue
        return question, requested, actual, query, attempts, group, result, text, attempt
    raise GenerationError(f"{ask.id}: no complete aligned evidence within the search budget")


def _search_answerable_scenario(
    project: Project,
    ask: AskRule,
    question: str,
    query: dict[str, Any],
    *,
    rng: random.Random,
    budget: _SearchBudget,
    ask_only,
    interpretation: str | None = None,
    reference_year: int | None = None,
) -> tuple[list[dict[str, Any]], Any, str, int]:
    conditional_embedding = ask.generation.context_strategy == "conditional"
    evidence_query = dict(query)
    if reference_year is None and any(
        "reference_year" in step.bindings.values() for step in ask.generation.evidence_rules
    ):
        raise GenerationError(f"{ask.id} needs an explicit reference_year for dated evidence")
    if reference_year is not None:
        evidence_query["reference_year"] = reference_year
    if _keeps_target(project, ask, ask_only):
        return [], ask_only, question, 0
    premise_rules = {rule.id: rule for rule in project.registry.rules}
    supported = {item.id for item in list_rule_availability(project)
                 if item.supported and item.id in premise_rules}
    generated: list[dict[str, Any]] = []
    seen_sentences: set[str] = set()

    # Some consumers need a complete fact family rather than one arbitrary
    # quantity. The owning ask can preregister ordinary premise rules and map
    # their slots to query fields. This is still grammar-driven generation:
    # no sentence template or expected answer appears here, and ``solve`` is
    # the sole oracle for whether the realized evidence actually suffices.
    # Give the authored evidence family the caller's search budget. A wider
    # vocabulary changes deterministic draws, and independently valid premises
    # can describe an impossible combined balance. A fixed small retry count
    # could abandon the required family before finding compatible quantities.
    steps = []
    for step in ask.generation.evidence_rules:
        members = _query_field_value(evidence_query, step.for_each) if step.for_each else [None]
        if not isinstance(members, list) or not members or (step.for_each and
                not all(isinstance(member, str) and member for member in members)):
            raise GenerationError(f"{ask.id} needs a complete list of evidence participants")
        steps.extend((step, member) for member in members)
    evidence_steps = len(steps)
    plan_attempts = budget.limit // evidence_steps if evidence_steps else 0
    last_failure = None
    for _plan_attempt in range(plan_attempts):
        planned: list[dict[str, Any]] = []
        for step, member in steps:
            if step.rule not in supported:
                raise GenerationError(
                    f"ask evidence rule {step.rule!r} is not generatable"
                )
            identity_bindings = dict(step.identities)
            surface_bindings = dict(step.surfaces)
            rule = premise_rules[step.rule]
            tokens_by_slot = {
                token.slot: token
                for _, token, _ in _leaf_tokens(rule.match["sentence"])
                if token.slot is not None
            }
            for slot, field in step.bindings.items():
                value = member if field == "$member" else _query_field_value(evidence_query, field)
                if not isinstance(value, (str, int, float)) or not str(value).strip():
                    raise GenerationError(
                        f"ask evidence binding {slot!r} needs scalar query field "
                        f"{field!r}"
                    )
                token = tokens_by_slot.get(slot)
                if token is not None and token.type == "number":
                    try:
                        numeric = float(value)
                    except (TypeError, ValueError) as exc:
                        raise GenerationError(
                            f"ask evidence binding {slot!r} needs numeric query "
                            f"field {field!r}"
                        ) from exc
                    if numeric.is_integer():
                        surface_bindings[slot] = str(int(numeric))
                    else:
                        surface_bindings[slot] = str(numeric)
                else:
                    identity_bindings[slot] = str(value)
            budget.spend()  # only complete plans enter this loop
            try:
                candidate = generate_candidate(
                    project,
                    rule_id=step.rule,
                    seed=rng.getrandbits(63),
                    max_attempts=max(16, _SCENARIO_PREMISE_ATTEMPTS),
                    locked_bindings=surface_bindings,
                    identity_bindings=identity_bindings,
                ).to_json()
            except GenerationError as exc:
                budget.reject("binding", exc, [step.rule])
                last_failure = f"{step.rule}: {exc}"
                break
            planned.append(candidate)
            if candidate["sentence"] not in seen_sentences:
                seen_sentences.add(candidate["sentence"])
                generated.append(candidate)
        if len(planned) != evidence_steps:
            continue
        solved = _try_solve_text(
            project,
            planned,
            question,
            conditional_embedding=conditional_embedding,
            reference_year=reference_year,
            interpretation=interpretation,
        )
        if not budget.rejected_read(project, ask, solved, planned):
            minimal, result, text = _minimal_committed_premises(
                project,
                planned,
                question,
                solved=solved,
                conditional_embedding=conditional_embedding,
                reference_year=reference_year,
                interpretation=interpretation,
            )
            return minimal, result, text, budget.used

    # Keep room for pairs and triples when there are many singletons.
    # Each combination is a solver call and spends the same finite budget.
    remaining = budget.limit - budget.used
    singles = remaining - remaining // 3
    plans = [
        (
            score,
            len(rule.emits),
            sum(1 for _ in _leaf_tokens(rule.match["sentence"])),
            rule.id,
            locks,
        )
        for rule in project.registry.rules
        if rule.id in supported
        for score, locks in _emit_lock_variants(rule, query, project)
    ] if singles else []
    plans.sort(
        key=lambda item: (
            -item[0],
            item[1],
            item[2],
            item[3],
            tuple(sorted(item[4].items())),
        )
    )
    # Reserve checks for combinations only while there are enough distinct
    # premises to form them. An empty pool used to strand a third of the budget.
    for index, (_, _, _, rule_id, identity_locks) in enumerate(plans):
        if budget.used >= budget.limit:
            break
        if index >= singles and len(generated) >= 2:
            size = min(12, len(generated))
            combinations_left = size * (size - 1) * (size + 1) // 6
            if combinations_left >= budget.limit - budget.used:
                break
        budget.spend()
        try:
            surface_locks = _emit_feature_surface_locks(
                project, premise_rules[rule_id], query, identity_locks, rng,
            )
            candidate = generate_candidate(
                project,
                rule_id=rule_id,
                seed=rng.getrandbits(63),
                max_attempts=_SCENARIO_PREMISE_ATTEMPTS,
                identity_bindings=identity_locks,
                locked_bindings=surface_locks,
            ).to_json()
        except GenerationError as exc:
            budget.reject("realization", exc, [rule_id])
            continue
        if candidate["sentence"] in seen_sentences:
            budget.reject("duplicate", "this premise has already been tried", [rule_id])
            continue
        seen_sentences.add(candidate["sentence"])
        generated.append(candidate)
        solved = _try_solve_text(
            project,
            [candidate],
            question,
            conditional_embedding=conditional_embedding,
            reference_year=reference_year,
            interpretation=interpretation,
        )
        if not budget.rejected_read(project, ask, solved, [candidate]):
            text, result = solved
            return [candidate], result, text, budget.used

    # All-or-nothing series, combined totals, and other complete-group asks
    # may need several independently generated premises. Keep the search
    # bounded and deterministic; the ordinary solver remains the only oracle.
    pool = generated[:12]
    for size in (2, 3):
        remaining = budget.limit - budget.used
        checks = (remaining + 1) // 2 if size == 2 and len(pool) >= 3 else remaining
        for group in islice(combinations(pool, size), checks):
            budget.spend()
            solved = _try_solve_text(
                project,
                list(group),
                question,
                conditional_embedding=conditional_embedding,
                reference_year=reference_year,
                interpretation=interpretation,
            )
            if budget.rejected_read(project, ask, solved, group):
                continue
            text, result = solved
            minimal, result, text = _minimal_committed_premises(
                project,
                list(group),
                question,
                solved=solved,
                conditional_embedding=conditional_embedding,
                reference_year=reference_year,
                interpretation=interpretation,
            )
            return minimal, result, text, budget.used
    if not generated:
        budget.reject("missing evidence", "no distinct supporting premise could be generated")
    raise GenerationError(
        "no complete scenario was found within the evidence budget from supported "
        f"generated rules after {budget.used} deterministic checks "
        f"({len(generated)} distinct premises)"
        + (f". Last evidence failure: {last_failure}" if last_failure else "")
    )


def _validated_ask_lock_variants(
    project: Project,
    ask: AskRule,
    premises: tuple[dict[str, Any], ...],
) -> list[tuple[int, dict[str, str]]]:
    """Invert shared fact/query fields into ranked ask identity locks.

    A literal resolve value is evidence-bearing too.  For example,
    ``ask/how-old-is`` fixes ``measure: year`` rather than exposing a measure
    slot.  Counting that exact literal match, with a small specificity bonus,
    keeps a dimension-specific ask ahead of a generic ask that merely happens
    to expose more vocabulary slots.
    """

    facts = [fact for premise in premises for fact in premise.get("facts", [])]
    tokens = {
        token.slot: token
        for _, token, _parent in _leaf_tokens(ask.match["question"])
        if token.slot is not None
    }
    source_locks: dict[str, str] = {}
    source_bindings_compatible = True
    for ask_slot, premise_slot in ask.generation.validated_source_bindings.items():
        source_surfaces = {
            str(fact["derivation"]["bindings"][premise_slot])
            for fact in facts
            if isinstance(fact.get("derivation"), dict)
            and isinstance(fact["derivation"].get("bindings"), dict)
            and fact["derivation"]["bindings"].get(premise_slot)
        }
        if not source_surfaces:
            continue
        if len(source_surfaces) != 1:
            source_bindings_compatible = False
            break
        source_surface = next(iter(source_surfaces))
        compatible_surfaces = {
            filler.surface
            for filler in _ask_token_domain(project, ask, tokens[ask_slot])
            if filler.surface.casefold() == source_surface.casefold()
        }
        if len(compatible_surfaces) != 1:
            source_bindings_compatible = False
            break
        source_locks[ask_slot] = next(iter(compatible_surfaces))
    if not source_bindings_compatible:
        return []
    mappings = [ask.resolves, *(choice.resolves for choice in ask.interpretations)]
    variants: list[tuple[int, dict[str, str]]] = []
    for mapping in mappings:
        locks: dict[str, str] = dict(source_locks)
        literal_matches = 0
        for field, raw in mapping.items():
            if not isinstance(raw, str):
                continue
            values = {
                str(fact["fields"][field])
                for fact in facts
                if isinstance(fact.get("fields"), dict)
                and isinstance(fact["fields"].get(field), str)
                and fact["fields"][field]
            }
            match = _WHOLE_TEMPLATE.fullmatch(raw)
            if match is None:
                if raw.casefold() in {value.casefold() for value in values}:
                    literal_matches += 1
                continue
            if field.startswith("evidence_") and match.group(2) == "surface":
                # Provenance policy may depend on the exact inflected surface
                # even when the semantic fact field stores its lemma (``was``
                # -> verb ``be``). Generated premise evidence already records
                # the matcher bindings in its derivation, so preserve that
                # surface when fabricating an ask from validated evidence.
                # This is generic over every evidence field and slot; no tense
                # word or vocabulary item is named in Python.
                bound_values = {
                    str(fact["derivation"]["bindings"][match.group(1)])
                    for fact in facts
                    if isinstance(fact.get("derivation"), dict)
                    and isinstance(fact["derivation"].get("bindings"), dict)
                    and fact["derivation"]["bindings"].get(match.group(1))
                }
                if len(bound_values) == 1:
                    locks[match.group(1)] = next(iter(bound_values))
                continue
            if len(values) == 1:
                locks[match.group(1)] = next(iter(values))
        for slot, binding in ask.generation.validated_slot_bindings.items():
            token = tokens[slot]
            surfaces: set[str] = set()
            for fact in facts:
                fields = fact.get("fields")
                if not isinstance(fields, dict):
                    continue
                identity = fields.get(binding.identity_field)
                requested_value = (
                    fields.get(binding.value_field)
                    if binding.value_field is not None
                    else None
                )
                if not isinstance(identity, str) or not identity:
                    continue
                for filler in _ask_token_domain(project, ask, token):
                    if filler.identity.casefold() != identity.casefold():
                        continue
                    if binding.value_field is not None:
                        if not isinstance(
                            filler.value, (int, float)
                        ) or not isinstance(requested_value, (int, float)):
                            continue
                        if float(filler.value) != float(requested_value):
                            continue
                    surfaces.add(filler.surface)
            if len(surfaces) == 1:
                locks[slot] = next(iter(surfaces))
        matched_fields = len(locks) + literal_matches
        variants.append((2 * matched_fields + literal_matches, locks))
    unique: dict[tuple[tuple[str, str], ...], int] = {}
    for score, locks in variants:
        key = tuple(sorted(locks.items()))
        unique[key] = max(score, unique.get(key, -1))
    return sorted(
        ((score, dict(key)) for key, score in unique.items()),
        key=lambda item: (-item[0], tuple(sorted(item[1].items()))),
    )


def _validated_query_aligns_with_premises(
    ask: AskRule,
    query: dict[str, Any],
    premises: list[dict[str, Any]],
) -> bool:
    """Require generated query identities to cohere in retained evidence.

    Only direct ``{slot}`` resolve fields are checked: those are the lexical
    identities actually asserted by the generated question.  Constant and
    derived query controls remain the ask/consumer contract.  At least one
    retained fact must jointly support every comparable direct field, so an
    entity from one premise and an unrelated verb from another cannot be
    spliced into a superficially answerable ask.
    """

    facts = [fact for premise in premises for fact in premise.get("facts", [])]
    mappings = [ask.resolves, *(choice.resolves for choice in ask.interpretations)]
    for mapping in mappings:
        comparable: dict[str, str] = {}
        for field, raw in mapping.items():
            if not isinstance(raw, str) or _WHOLE_TEMPLATE.fullmatch(raw) is None:
                continue
            query_value = query.get(field)
            if not isinstance(query_value, str) or not query_value:
                continue
            if any(
                isinstance(fact.get("fields"), dict)
                and isinstance(fact["fields"].get(field), str)
                and fact["fields"][field]
                for fact in facts
            ):
                comparable[field] = query_value.casefold()
        if not comparable:
            return True
        if any(
            isinstance(fact.get("fields"), dict)
            and all(
                isinstance(fact["fields"].get(field), str)
                and fact["fields"][field].casefold() == expected
                for field, expected in comparable.items()
            )
            for fact in facts
        ):
            return True
    return False


def _search_validated_premise_scenario(
    project: Project,
    ask: AskRule,
    *,
    seed: int,
    locked_bindings: dict[str, str],
    max_attempts: int,
    max_search_attempts: int,
    reviewed_surfaces: dict[str, int],
    premise_pool: list[dict[str, Any]],
    reference_year: int | None = None,
) -> tuple[
    str,
    dict[str, str],
    dict[str, str],
    dict[str, Any],
    int,
    list[dict[str, Any]],
    Any,
    str,
    int,
]:
    """Generate an ask whose only evidence is replay-valid human review."""

    if not premise_pool:
        raise GenerationError("this project has no replay-valid premise reviews")
    # Reviews are grouped in rule-id order, which has no bearing on whether a
    # premise can support this ask.  Rank the complete pool for the selected
    # ask before bounding combination search.  The old ``pool[:24]`` silently
    # excluded useful later evidence and then spent the whole budget replaying
    # irrelevant early reviews.
    # Prefer an existing reviewed witness of a declared premise plan.
    # Common fields alone (entity, verb, container) can otherwise fill the
    # entire bounded pool with evidence of a different semantic kind.
    scenario = ask.generation.scenario
    sources = tuple(sorted(step.rule for step in scenario.steps if step.rule)) if scenario else ()

    def source(premise):
        return premise.get("target_rule") or ""

    ranked_pool: list[tuple[int, int, dict[str, Any]]] = []
    for index, premise in enumerate(premise_pool):
        score = max(
            (
                variant_score
                for variant_score, _locks in _validated_ask_lock_variants(
                    project, ask, (premise,)
                )
            ),
            default=0,
        )
        ranked_pool.append((score, index, premise))
    ranked_pool.sort(key=lambda item: (source(item[2]) not in sources, -item[0], item[1]))
    plans: list[tuple[int, int, tuple[str, ...], tuple[dict[str, Any], ...], dict[str, str]]] = []
    bounded_pool = [
        premise
        for _score, _index, premise in ranked_pool[:_MAX_VALIDATED_PREMISE_POOL]
    ]
    for size in (1, 2, 3):
        for group in combinations(bounded_pool, size):
            ids = tuple(str(item.get("validated_review_id") or "") for item in group)
            for score, locks in _validated_ask_lock_variants(
                project, ask, group
            ):
                plans.append((score, size, ids, group, locks))
    plans.sort(key=lambda item: (
        bool(sources) and tuple(sorted(map(source, item[3]))) != sources,
        -item[0], item[1], item[2],
    ))
    rng = random.Random(seed)
    search_attempts = 0
    last_error: Exception | None = None
    for _score, _size, _ids, group, derived_locks in plans:
        if search_attempts >= max_search_attempts:
            break
        search_attempts += 1
        locks = {**derived_locks, **locked_bindings}
        try:
            question, requested, actual, query, attempts = _generate_ask_surface(
                project,
                ask,
                seed=rng.getrandbits(63),
                locked_bindings=locks,
                max_attempts=min(
                    max_attempts,
                    _MAX_VALIDATED_SURFACE_ATTEMPTS,
                ),
                scenario_mode="validated_premises",
                reviewed_surfaces=reviewed_surfaces,
            )
        except GenerationError as exc:
            last_error = exc
            continue
        if solve(
            question,
            project.registry,
            tracing=False,
            reference_year=reference_year,
        ).answer.committed:
            continue
        conditional_embedding = (
            ask.generation.context_strategy == "conditional"
        )
        solved = _try_solve_text(
            project,
            list(group),
            question,
            conditional_embedding=conditional_embedding,
            reference_year=reference_year,
        )
        if solved is None or not _keeps_target(project, ask, solved[1]):
            continue
        minimal, result, text = _minimal_committed_premises(
            project,
            list(group),
            question,
            solved=solved,
            conditional_embedding=conditional_embedding,
            reference_year=reference_year,
        )
        # Minimization can remove the premise that licensed a generated slot.
        # Recheck against the evidence that will actually be shown and saved;
        # a committed number is insufficient when the retained facts say
        # ``verb: be`` but the question asks with an unrelated ``verb: own``.
        if not _validated_query_aligns_with_premises(ask, query, minimal):
            last_error = GenerationError(
                "generated ask identities are unsupported by retained evidence"
            )
            continue
        return (
            question,
            requested,
            actual,
            query,
            attempts,
            minimal,
            result,
            text,
            search_attempts,
        )
    raise GenerationError(
        "no answerable scenario was found from replay-valid reviewed premises "
        f"after {search_attempts} deterministic checks"
        + (f": {last_error}" if last_error else "")
    )


def _validated_ask_frontier(
    project: Project,
    asks: list[AskRule],
    premise_pool: list[dict[str, Any]],
    *,
    target_counts: dict[str, int],
    consumer_counts: dict[str, int],
    premise_rule_usage: dict[str, int],
    typed_sources: dict[str, set[str]],
) -> list[AskRule]:
    """Order asks by unexplored evidence, consumer/target novelty, then coherence.

    Field overlap is useful for locating possible evidence, but it is not a
    semantic proof: a ``Rate`` and a ``Quantity`` can expose the same entity,
    measure, and verb fields while supporting different consumers.  The old
    compatibility-first sort consequently kept returning age surfaces and
    hid every candidate below an eight-ask cutoff.  Human-confirmed use of a
    premise rule is the stronger authoring signal.  We therefore advance the
    least-used evidence family first, then the least-reviewed semantic
    consumer and ask target, and use overlap only to rank otherwise equal
    possibilities. Ordinary ``solve`` remains the sole acceptance oracle.
    """

    ranked: list[tuple[int, int, int, int, int, AskRule]] = []
    for position, ask in enumerate(asks):
        # Typed operands have no English identity slots to invert. Score
        # the actual reviewed paths instead. The solver still checks each join.
        possibilities = [(premise_rule_usage.get(source, 0), -1, 0)
                         for source in typed_sources.get(ask.id, ())]
        for premise_position, premise in enumerate(() if ask.id in typed_sources else premise_pool):
            score = max(
                (
                    variant_score
                    for variant_score, _locks in _validated_ask_lock_variants(
                        project, ask, (premise,)
                    )
                ),
                default=0,
            )
            if score <= 0:
                continue
            rule_id = str(premise.get("target_rule") or "")
            possibilities.append(
                (
                    premise_rule_usage.get(rule_id, 0),
                    -score,
                    premise_position,
                )
            )
        best = min(possibilities, default=(10**9, 0, 10**9))
        mappings = [
            ask.resolves,
            *(choice.resolves for choice in ask.interpretations),
        ]
        consumers = {
            mapping.get("consumer")
            for mapping in mappings
            if isinstance(mapping.get("consumer"), str)
            and not str(mapping["consumer"]).startswith("{")
        }
        consumer_count = min(
            (consumer_counts.get(str(consumer), 0) for consumer in consumers),
            default=10**9,
        )
        ranked.append(
            (
                best[0],
                consumer_count,
                target_counts.get(ask.id, 0),
                best[1],
                position,
                ask,
            )
        )
    ranked.sort(key=lambda item: item[:4])
    return [item[-1] for item in ranked]


def generate_ask_scenario(
    project: Project,
    *,
    ask_id: str | None = None,
    seed: int | None = None,
    scenario_mode: AskScenarioMode = "ask_only",
    reference_year: int | None = None,
    interpretation: str | None = None,
    locked_bindings: dict[str, str] | None = None,
    max_attempts: int = 64,
    max_search_attempts: int = 48,
    ask_form: str | None = None,
    generation_path: str | None = None,
    _diversity=None,
) -> AskScenarioCandidate:
    """Generate one exact ask and optionally its smallest found evidence set."""

    if scenario_mode not in {
        "ask_only", "answerable", "validated_premises", "missing_evidence"
    }:
        raise GenerationError(f"unknown ask scenario mode {scenario_mode!r}")
    if max_search_attempts < 0:
        raise GenerationError("max_search_attempts must be nonnegative")
    if interpretation is not None and ask_id is None:
        raise GenerationError("Selecting an interpretation requires an ask rule ID.")
    if ask_form is not None and ask_id is None:
        raise GenerationError("Selecting a question form requires an ask rule ID.")
    seed = secrets.randbits(63) if seed is None else seed
    rng = random.Random(seed)
    locks = dict(locked_bindings or {})
    from .catalogue import Catalogue
    catalogue = Catalogue(project.registry)
    if generation_path is not None and (ask_id not in catalogue.calculations or not ask_form):
        raise GenerationError("A mathematical path requires a calculation reader and question form.")
    if ask_id in catalogue.calculations:
        from .calculations import scenario
        if interpretation:
            raise GenerationError("Confirm calculation assumptions on the exact generated document.")
        return scenario(project, ask_id, ask_form, scenario_mode, seed, reference_year, locks,
                        max_attempts, _SearchBudget(max_search_attempts), diversity=_diversity,
                        generation_path=generation_path)
    asks = {ask.id: ask for ask in project.registry.asks if not ask.match["question"][0].syntax}
    if ask_id is not None:
        ask = asks.get(ask_id)
        if ask is None:
            raise GenerationError(f"unknown ask rule {ask_id!r}")
        # Interpretation is shared by all surfaces. Report the missing
        # choice before form filtering or evidence/review lookup.
        if (ask.interpretations and not interpretation and scenario_mode != "ask_only"):
            raise GenerationError(f"{ask.id} requires clarification before evidence selection")
        if not ask.alternate_forms and (mode_blockers := _ask_mode_blockers(
            project, ask, scenario_mode, interpretation=interpretation
        )):
            raise GenerationError(
                f"{ask.id} is blocked in {scenario_mode}: "
                f"{'; '.join(mode_blockers)}"
            )
        ask_candidates = [ask]
    # A fixed construction has no surface-ranking decision. A closed
    # reviewed join needs only its named sources, including noncanonical rows.
    targeted = asks[ask_id].question_forms() if ask_id is not None else ()
    fixed = bool(targeted) and all(form.generation.scenario for form in targeted)
    joined_target = fixed and all(any(s.review_fields for s in form.generation.scenario.steps)
                                  for form in targeted)
    skip_ranking = ((fixed and scenario_mode == "answerable")
                    or (joined_target and scenario_mode == "validated_premises"))
    reviewed_surfaces = {} if skip_ranking else ask_review_surface_counts(project)
    validated_pool = []
    if scenario_mode == "validated_premises":
        sources = frozenset(
            source for form in project.registry.ask_forms
            if (ask_id is None or ask_id == form.id) and form.generation.scenario
            for step in form.generation.scenario.steps for source in step.review_sources
        )
        if ask_id is None and not locks:
            sources = sources.union(catalogue.declarations)
        validated_pool = (validated_premise_candidates(project, preserve_bindings_for=sources,
                                                       only_named_sources=joined_target)
                          if sources else validated_premise_candidates(project))
        if not validated_pool and not joined_target:
            raise GenerationError("this project has no replay-valid premise reviews")
    if ask_id is None:
        typed_sources = {}
        if catalogue.calculations and not locks:
            grammar = project.registry.notation
            if scenario_mode == "validated_premises":
                from .calculations import reviewed_sources
                typed_sources = reviewed_sources(catalogue, validated_pool, max_attempts)
                # Only the matching grammar can consume a typed declaration.
                validated_pool = [r for r in validated_pool if r["target_rule"] not in catalogue.declarations]
                if not validated_pool:
                    asks.clear()
            for target, family in catalogue.calculations.items():
                if scenario_mode != "validated_premises" or target in typed_sources:
                    asks[target] = grammar.readers[family]
        supported = [
            asks[item.id]
            for item in list_ask_availability(project)
            if item.id in asks and item.supports(scenario_mode)
        ]
        if not supported:
            raise GenerationError("this project has no supported ask surfaces")
        review_counts = (
            ask_review_target_counts(
                project,
                scenario_mode="validated_premises",
            )
            if scenario_mode == "validated_premises"
            else ask_review_target_counts(project)
        )
        # Human-confirmed asks stay available, but random generation advances
        # the least validated target frontier first. Seeded rotation only
        # breaks ties, retaining exact reproducibility without allowing the
        # ledger to become a runtime input.
        start = rng.randrange(len(supported))
        rotated = supported[start:] + supported[:start]
        if scenario_mode == "answerable":
            # Rotation alone clusters ties in file order (often the same family).
            rng.shuffle(rotated)
        ordered = sorted(rotated, key=lambda ask: review_counts.get(ask.id, 0))
        if scenario_mode == "validated_premises" and (validated_pool or typed_sources):
            ordered = _validated_ask_frontier(
                project,
                ordered,
                validated_pool,
                target_counts=review_counts,
                consumer_counts=ask_review_consumer_counts(
                    project,
                    scenario_mode="validated_premises",
                ),
                premise_rule_usage=validated_premise_rule_usage_counts(project),
                typed_sources=typed_sources,
            )
            ask_candidates = ordered[:_MAX_RANDOM_VALIDATED_ASKS]
        elif scenario_mode == "answerable":
            ask_candidates = _answerable_frontier(ordered, planned_ids=catalogue.calculations)
        else:
            ask_candidates = ordered[:1]

    forms = [
        form for ask in ask_candidates
        for form in _candidate_ask_forms(project, ask, scenario_mode, locks, ask_form, interpretation)
    ]
    if not forms:
        raise GenerationError(f"No question form for {ask_id!r} supports the requested generation bindings.")
    last_error: Exception | None = None
    tried = set()
    diagnostics = []
    spent = 0
    for index, ask in enumerate(forms):
        limit = max_search_attempts
        if scenario_mode == "answerable":
            remaining = max_search_attempts - spent
            if index and remaining <= 0:
                break
            # Give later targets a fair chance. Unspent attempts roll forward.
            limit = min(remaining, max(1, remaining // (len(forms) - index)))
        tried.add(ask.id)
        budget = _SearchBudget(limit)
        try:
            if ask.id in catalogue.calculations:
                from .calculations import scenario
                candidate = scenario(project, ask.id, None, scenario_mode, seed, reference_year,
                                     locks, max_attempts, budget)
                return replace(candidate, search_attempts=spent + budget.used)
            aligned = ask.generation.evidence_plans and scenario_mode in {"answerable", "validated_premises"}
            plan = ask.generation.scenario
            joined = scenario_mode == "validated_premises" and plan and any(s.review_fields for s in plan.steps)
            constructive = joined or (plan and scenario_mode == "answerable")
            if constructive:
                from .scenario import construct_scenario

                (question, requested, actual, query, attempts, premises,
                 result, text, search_attempts) = construct_scenario(
                    project, ask, locks, rng, max_attempts, budget, reference_year, interpretation,
                    reviewed_pool=validated_pool if joined else None, diversity=_diversity,
                )
            elif aligned:
                (question, requested, actual, query, attempts, premises,
                 result, text, search_attempts) = _aligned_scenario(
                    project, ask, scenario_mode, locks, rng, max_attempts,
                    budget, reviewed_surfaces, reference_year, interpretation,
                )
            elif scenario_mode == "validated_premises":
                (
                    question,
                    requested,
                    actual,
                    query,
                    attempts,
                    premises,
                    result,
                    text,
                    search_attempts,
                ) = _search_validated_premise_scenario(
                    project,
                    ask,
                    seed=seed,
                    locked_bindings=locks,
                    max_attempts=max_attempts,
                    max_search_attempts=(
                        max_search_attempts
                        if ask_id is not None
                        else min(
                            max_search_attempts,
                            _MAX_RANDOM_VALIDATED_SEARCH_ATTEMPTS,
                        )
                    ),
                    reviewed_surfaces=reviewed_surfaces,
                    premise_pool=validated_pool,
                    reference_year=reference_year,
                )
            else:
                question, requested, actual, query, attempts = _generate_ask_surface(
                    project,
                    ask,
                    seed=seed,
                    locked_bindings=locks,
                    max_attempts=max_attempts,
                    scenario_mode=scenario_mode,
                    reviewed_surfaces=reviewed_surfaces,
                    interpretation=interpretation,
                    reference_year=reference_year,
                )
                result = solve(
                    question,
                    project.registry,
                    reference_year=reference_year,
                    interpretation=interpretation,
                )
                premises = []
                text = question
                search_attempts = 0
            if scenario_mode == "answerable" and not (aligned or constructive):
                premises, result, text, search_attempts = (
                    _search_answerable_scenario(
                        project,
                        ask,
                        question,
                        query,
                        rng=rng,
                        budget=budget,
                        ask_only=result,
                        interpretation=interpretation,
                        reference_year=reference_year,
                    )
                )
                if not result.answer.committed:  # pragma: no cover
                    raise GenerationError(
                        "answerable scenario search returned no commitment"
                    )
            elif scenario_mode == "missing_evidence" and result.answer.committed:
                raise GenerationError(
                    "the generated ask committed without premises, so it is not a "
                    "missing-evidence scenario"
                )
            if scenario_mode in {"answerable", "validated_premises"}:
                if result.question is None:
                    raise GenerationError(
                        "generated contextual scenario lost its question"
                    )
                final_match = result.matched_ask(project.registry)
                if final_match is None or (final_match[0].id, final_match[0].question_form) != (
                    ask.id, ask.question_form,
                ):
                    winner = None if final_match is None else final_match[0].id
                    raise GenerationError(
                        f"generated context did not activate {ask.id}; "
                        f"winner was {winner or 'none'}"
                    )
                _actual_ask, final_query, final_binding = final_match
                query = _json_value(final_query)
                # Constructive plans already verified the full surface, including
                # any separate possessive consumed alongside the head.
                if not constructive:
                    actual = _match_bindings(final_binding)
        except (GenerationError, ArithmeticError) as exc:
            last_error = exc
            if not budget.failures:
                plan = ask.generation.scenario
                if plan and scenario_mode == "answerable" and budget.limit < max(1, len(plan.steps)):
                    budget.reject("incomplete plan", exc, [step.rule or "fold" for step in plan.steps])
                else:
                    budget.reject("question" if not budget.used else "incomplete plan", exc)
            diagnostics.append(budget.report(ask))
            spent += budget.used
            if index + 1 < len(forms) and forms[index + 1].id == ask.id:
                continue
            if ask_id is not None or scenario_mode not in {
                "answerable", "validated_premises"
            }:
                if isinstance(exc, GenerationError):
                    exc.diagnostics = diagnostics
                    raise
                failure = GenerationError(str(exc))
                failure.diagnostics = diagnostics
                raise failure from exc
            continue

        if interpretation is not None:
            confirmed = result.answer.clarification
            if confirmed is None or confirmed.selected != interpretation:
                raise GenerationError("the ordinary reader did not confirm the requested interpretation")
            query = interpreted_query(query, interpretation)
        answer, answer_shape = _answer_json(result.answer)
        digest = hashlib.sha256(
            (
                f"{project.registry.fingerprint}\0{scenario_mode}\0{seed}\0"
                f"{reference_year}\0{ask.id}\0{text}"
                + (f"\0{interpretation}" if interpretation is not None else "")
            ).encode()
        ).hexdigest()[:20]
        source = (
            project.source_index.ask_forms.get((ask.id, ask.question_form))
            or project.source_index.asks.get(ask.id)
        )
        return AskScenarioCandidate(
            id=f"askgen-{digest}",
            project=project.doc.name,
            registry_fingerprint=project.registry.fingerprint,
            generator_version=ASK_GENERATOR_VERSION,
            scenario_mode=scenario_mode,
            seed=seed,
            reference_year=reference_year,
            target_ask=ask.id,
            interpretation=interpretation,
            ask_form=ask.question_form,
            consumer=(
                str(query.get("consumer"))
                if query.get("consumer") is not None
                else None
            ),
            question=(
                question[0].lower() + question[1:]
                if ask.generation.context_strategy == "conditional" and premises else question
            ),
            text=text,
            requested_bindings=requested,
            target_bindings=actual,
            question_frame=_json_value(result.question_frame.record()) if result.question_frame else None,
            question_status=result.question_status(),
            query=query,
            target_source=source.to_json() if source is not None else None,
            premises=tuple(premises),
            answer=answer,
            answer_shape=answer_shape,
            minimal=bool(constructive) or _premise_set_is_minimal(
                project,
                premises,
                question,
                result=result,
                conditional_embedding=(
                    ask.generation.context_strategy == "conditional"
                ),
                reference_year=reference_year,
                interpretation=interpretation,
            ),
            attempts=attempts,
            search_attempts=spent + budget.used if scenario_mode == "answerable" else search_attempts,
        )

    checks = f" using {spent} evidence checks" if scenario_mode == "answerable" else ""
    failure = GenerationError(
        f"no answerable scenario was found across {len(tried)} supported asks{checks}: "
        f"{last_error or 'no viable scenario'}"
    )
    failure.diagnostics = diagnostics
    raise failure
