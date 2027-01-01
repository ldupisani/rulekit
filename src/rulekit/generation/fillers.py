"""Lexical, numeric, counted, and qualified filler domains and caches for generation."""

from __future__ import annotations

from .. import cache as disk_cache
from ..execution import exhaustive
from .catalog_cache import catalogue_for

from collections import OrderedDict
from dataclasses import dataclass, replace
from functools import lru_cache, wraps
from itertools import batched, combinations, combinations_with_replacement, product
from math import comb
from pathlib import Path
from threading import RLock
from typing import Iterable, Literal

from ruamel.yaml import YAML

from ..numeric import scaled_fraction
from ..kernel.text_evidence import prefix_remainder
from ..data.registry import Registry, generation_counts
from ..data.schemas import (
    AskRule,
    MatchToken,
    PatternRule,
    VerbRolesCompatibilityPredicate,
    WherePredicate,
)
from ..data.sources import SourceRef
from ..kernel.engine import analyze
from ..kernel.numbers import is_positive_ordinal_form
from ..kernel.patterns import (
    SKIPPABLE_SENSES,
    _canonical_phrase,
    _category_enumeration,
    _slot_ok,
    _lemma_of,
    _naive_singular,
    is_bare_verb_form,
    is_finite_verb_form,
    is_singular_finite_form,
    matches_simple_tense,
    is_past_participle_form,
)
from .candidate import (
    RuleAvailability,
)


GENERATOR_VERSION = "g7-structural-context"
_SUPPORTED_SLOT_TYPES = frozenset(
    {
        "number",
        "fraction",
        "multiplier",
        "ratio",
        "nonunit_multiplier",
        "name",
        "noun",
        "entity",
        "verb",
        "word",
        "adjective",
        "percent",
        "nonstate_verb",
        "proper_name",
        "preposition",
        "common_noun",
        "plural",
        "bare_plural",
        "generic_plural",
        "counted",
        "qualified",
        "possessed",
        "pronoun",
        "modal",
        "future_modal",
        "date",
        "point",
        "formula",
        "ordinal",
        "scale_label",
    }
)
_SUPPORTED_CATEGORY_ROOTS = frozenset(
    {
        "operator",
        "noun",
        "verb",
        "adjective",
        "preposition",
        "pronoun",
        "modal",
        "aggregate",
        "comparative",
        "particle",
        "complementizer",
        "quantifier",
        "conjunction",
        "time",
        "adverb",
        "auxiliary",
        "negator",
        "existential",
        "possessive",
    }
)
_PUNCTUATION = frozenset({".", ",", "!", "?", ";", ":"})
_yaml = YAML(typ="rt")
_CACHE_LOCK = RLock()
_StructuralValues = tuple[tuple[str, tuple[str, ...]], ...]
_FixtureCacheKey = tuple[tuple[str, ...], _StructuralValues, _StructuralValues]
_DOMAIN_CACHE: OrderedDict[
    tuple[str, _FixtureCacheKey, bool, bool, str], list["_Filler"]
] = OrderedDict()
_BOUNDARY_DOMAIN_CACHE: OrderedDict[
    tuple[str, _FixtureCacheKey, str],
    tuple[list["_Filler"], str, str] | None,
] = OrderedDict()
_AVAILABILITY_CACHE: OrderedDict[
    tuple[str, _FixtureCacheKey], tuple[RuleAvailability, ...]
] = OrderedDict()
_MAX_DOMAIN_CACHE_ENTRIES = 4096
_FILLER_CACHE: OrderedDict[tuple, list["_Filler"]] = OrderedDict()
_MAX_FILLER_CACHE_ENTRIES = 256
_SELECTIONAL_FRAME_CACHE: OrderedDict[
    tuple[str, str, tuple[str, ...]], tuple
] = OrderedDict()
_MAX_AVAILABILITY_CACHE_ENTRIES = 32


class GenerationError(ValueError):
    """A selected rule cannot produce a generation candidate."""

    diagnostics: list[dict] | None = None


@dataclass(frozen=True)
class _Filler:
    surface: str
    identity: str
    owner: str | None = None
    number: Literal["singular", "plural"] | None = None
    label: str | None = None
    qualifier: str | None = None
    reference_form: Literal["bare", "definite"] | None = None
    kind: str | None = None
    value: float | None = None


def _filler_in_category(
    filler: _Filler, category: str, reg: Registry
) -> bool:
    """Mirror scalar matching: category membership may use surface or lemma."""

    return reg.word_in_category(filler.surface.casefold(), category) or (
        category not in reg.surface_only_categories
        and reg.word_in_category(filler.identity, category)
    )


def _filler_satisfies_selectional_role(
    filler: _Filler,
    category: str,
    number: str | None,
    slot: str,
    compatibility: VerbRolesCompatibilityPredicate,
    reg: Registry,
) -> bool:
    if number is not None and filler.number != number:
        return False
    return (
        slot in compatibility.allow_proper_name and filler.kind == "name"
    ) or (
        slot in compatibility.allow_plural_pronoun
        and (
            filler.kind == "pronoun"
            # Open word slots have no selected sense yet. Preserve their
            # lexical pronoun option; the normal round trip checks the read.
            or (
                filler.kind is None
                and _filler_in_category(filler, "pronoun", reg)
            )
        )
        and filler.number == "plural"
    ) or (
        slot in compatibility.allow_plural_class
        and filler.number == "plural"
    ) or _filler_in_category(filler, category, reg)


def _selectional_assignment_compatible(
    verb: _Filler,
    assignments: dict[str, _Filler],
    compatibility: VerbRolesCompatibilityPredicate,
    reg: Registry,
) -> bool:
    """Whether one complete lexical frame accepts all currently known roles."""

    # A domain probe can test thousands of fillers against the same verb.
    # Only role assignments vary: the most-specific frames and their declared
    # category restriction are immutable for one registry fingerprint.
    # Match the reader's surface-first frame lookup; an inflected form may
    # declare a frame even when its bare lemma is intentionally absent.
    word = verb.surface.casefold()
    key = (reg.fingerprint, word, tuple(compatibility.frame_categories))
    with _CACHE_LOCK:
        frames = _SELECTIONAL_FRAME_CACHE.get(key)
        if frames is not None:
            _SELECTIONAL_FRAME_CACHE.move_to_end(key)
    if frames is None:
        frames = reg.selectional_frames(word, compatibility.frame_categories)
        with _CACHE_LOCK:
            _SELECTIONAL_FRAME_CACHE[key] = frames
            _SELECTIONAL_FRAME_CACHE.move_to_end(key)
            while len(_SELECTIONAL_FRAME_CACHE) > _MAX_DOMAIN_CACHE_ENTRIES:
                _SELECTIONAL_FRAME_CACHE.popitem(last=False)
    if not frames:
        return not compatibility.require_declared_frame
    for frame_category, frame in frames:
        if not set(compatibility.roles) <= set(frame):
            continue
        if all(
            _filler_satisfies_selectional_role(
                assignments[slot],
                frame[semantic_role],
                reg.selectional_role_number(frame_category, semantic_role),
                slot,
                compatibility,
                reg,
            )
            for semantic_role, slots in compatibility.roles.items()
            for slot in slots
            if slot in assignments
        ):
            return True
    return False


def _filler_categories_overlap(
    left: _Filler, right: _Filler, reg: Registry
) -> bool:
    """Whether generated noun roles have unresolved category containment."""

    if left.kind != "noun" or right.kind != "noun":
        return False
    if left.label and right.label and left.label != right.label:
        return False
    if left.owner and right.owner and left.owner != right.owner:
        return False
    return reg.category_terms_overlap(left.identity, right.identity)


def _filler_category_term_contains(
    collection: _Filler, member: _Filler, reg: Registry
) -> bool:
    """Whether a generated collection term contains a generated member.

    Plural and category-gated noun domains do not need the ``kind='noun'``
    marker used by open entity domains. Positive membership nevertheless
    needs the same registry taxonomy check, while independently labelled or
    owned referents must remain distinct.
    """

    if collection.label and member.label and collection.label != member.label:
        return False
    if collection.owner and member.owner and collection.owner != member.owner:
        return False
    return reg.category_term_contains(collection.identity, member.identity)


@dataclass(frozen=True)
class _Fixtures:
    names: tuple[str, ...]
    sources: dict[str, SourceRef]
    structural_values: _StructuralValues = ()
    name_groups: _StructuralValues = ()
    # Review policy does not affect sampling or the domain cache key.
    review_diagnostics: tuple[tuple[str, str], ...] = ()

    def names_for(self, group: str | None) -> tuple[str, ...]:
        return self.names if group is None else dict(self.name_groups).get(group, ())

    def values_for(self, slot_type: str | None) -> tuple[str, ...]:
        if slot_type is None:
            return ()
        return dict(self.structural_values).get(slot_type, ())

    @property
    def cache_key(self) -> _FixtureCacheKey:
        return self.names, self.structural_values, self.name_groups


def _load_fixtures(project_root: Path) -> _Fixtures:
    """Load generation fixtures once per exact on-disk revision.

    Ask realization consults the fixture domains for several tokens on every
    deterministic attempt.  Reparsing the same YAML at each lookup made a
    bounded scenario search behave like an unbounded request.  The file
    revision remains part of the key so Designer edits become visible without
    restarting the server.
    """

    path = project_root / "generation.yaml"
    try:
        stat = path.stat()
    except FileNotFoundError:
        return _Fixtures(names=(), sources={}, structural_values=())
    return _load_fixtures_revision(path, stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=32)
def _load_fixtures_revision(
    path: Path,
    _mtime_ns: int,
    _size: int,
) -> _Fixtures:
    """Parse one immutable fixture-file revision."""

    # Replay and catalogue workers can miss the LRU simultaneously. The
    # round-trip loader has mutable parser state even on read-only inputs.
    with _CACHE_LOCK:
        raw = _yaml.load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("format") != "rulekit/generation@1":
        raise GenerationError(
            f"{path}: expected a rulekit/generation@1 mapping"
        )
    names = raw.get("names")
    if not isinstance(names, list) or not names:
        raise GenerationError(f"{path}: names must be a non-empty list")
    if any(
        not isinstance(name, str)
        or not name
        or name.strip() != name
        or any(ch.isspace() for ch in name)
        for name in names
    ):
        raise GenerationError(
            f"{path}: generation names must be non-empty, single-token strings"
        )
    if len(set(names)) != len(names):
        raise GenerationError(f"{path}: names must be unique")
    raw_structural_values = raw.get("structural_values", {})
    if not isinstance(raw_structural_values, dict):
        raise GenerationError(f"{path}: structural_values must be a mapping")
    supported_structural_types = {"date", "point", "formula", "ordinal", "scale_label", "name_tail"}
    unknown_structural_types = (
        set(raw_structural_values) - supported_structural_types
    )
    if unknown_structural_types:
        raise GenerationError(
            f"{path}: unsupported structural value types: "
            + ", ".join(sorted(unknown_structural_types))
        )
    structural_values: list[tuple[str, tuple[str, ...]]] = []
    for slot_type, values in sorted(raw_structural_values.items()):
        if (
            not isinstance(values, list)
            or not values
            or any(
                not isinstance(value, str)
                or not value
                or value.strip() != value
                or slot_type != "name_tail" and any(ch.isspace() for ch in value)
                for value in values
            )
        ):
            raise GenerationError(
                f"{path}: structural_values.{slot_type} must be a non-empty "
                "list of single-token strings"
            )
        if len(set(values)) != len(values):
            raise GenerationError(
                f"{path}: structural_values.{slot_type} must be unique"
            )
        if slot_type == "name_tail" and not all(
                prefix_remainder(f"{names[0]} {v}", names[0], "capitalized-tail") for v in values):
            raise GenerationError(f"{path}: invalid name tail spelling")
        if slot_type == "ordinal" and not all(map(is_positive_ordinal_form, values)):
            raise GenerationError(f"{path}: expected positive digit ordinals")
        if slot_type == "scale_label" and not all(
                len(v) == 1 and v.isalpha() and v.isupper() for v in values):
            raise GenerationError(f"{path}: expected uppercase assessment labels")
        structural_values.append((slot_type, tuple(values)))
    groups = raw.get("name_groups", {})
    if not isinstance(groups, dict):
        raise GenerationError(f"{path}: name_groups must be a mapping")
    for group, members in groups.items():
        if (not isinstance(group, str) or not group or not isinstance(members, list) or not members
                or any(not isinstance(w, str) or not w or any(c.isspace() for c in w) for w in members)
                or len({w.casefold() for w in members}) != len(members)):
            raise GenerationError(f"{path}: invalid name group {group!r}")
    diagnostics = raw.get("review_diagnostics", {})
    if not isinstance(diagnostics, dict) or any(
        not isinstance(key, str) or not key.strip() or not isinstance(value, str) or not value.strip()
        for key, value in diagnostics.items()
    ):
        raise GenerationError(f"{path}: review_diagnostics must map rule IDs to reasons")
    sources: dict[str, SourceRef] = {}
    for members in [names, *groups.values()]:
        for index, name in enumerate(members):
            try:
                line, column = members.lc.item(index)
            except (AttributeError, KeyError, TypeError):
                line, column = 0, 0
            sources[name.casefold()] = SourceRef(
                path=path.resolve(),
                line=line + 1,
                column=column + 1,
                kind="generation-fixture",
                label=name,
            )
    return _Fixtures(
        names=tuple(names),
        sources=sources,
        structural_values=tuple(structural_values),
        name_groups=tuple((key, tuple(values)) for key, values in sorted(groups.items())),
        review_diagnostics=tuple(diagnostics.items()),
    )


def _flat_sentence(rule: PatternRule) -> list[MatchToken] | None:
    seq = rule.match.get("sentence")
    if seq is None or (seq and isinstance(seq[0], list)):
        return None
    if seq and seq[-1].lookahead and "." in seq[-1].lit_options:
        # In isolation only the sentence terminator supplies this boundary.
        return [*seq[:-1], MatchToken(lit=".", consume_skipped=True)]
    return seq  # type: ignore[return-value]


def _token_nodes(
    tokens: list[MatchToken],
    *,
    parent_path: tuple[int, ...] = (),
    optional_ancestors: tuple[tuple[int, ...], ...] = (),
):
    """Yield every token recursively with its stable YAML path."""

    for token_no, token in enumerate(tokens):
        path = (*parent_path, token_no)
        yield path, token, optional_ancestors
        if token.opt is not None:
            yield from _token_nodes(
                token.opt,
                parent_path=path,
                optional_ancestors=(*optional_ancestors, path),
            )


def _leaf_tokens(tokens: list[MatchToken]):
    """Yield realizable tokens inside arbitrarily nested optional groups."""

    for path, token, optional_ancestors in _token_nodes(tokens):
        if token.opt is None:
            yield path, token, optional_ancestors


def _token_blockers(token: MatchToken, reg: Registry) -> list[str]:
    blockers: list[str] = []
    if token.context_role or token.lookahead:
        blockers.append("clause attachment needs an adjoining clause")
    if token.opt is not None:
        for child in token.opt:
            blockers.extend(_token_blockers(child, reg))
        return blockers
    if token.span and not (token.elapsed_time or token.generation_name_tail or token.generation_name_pair or token.generation_enumeration or token.generation_phrase):
        blockers.append("span capture has no current realizer")
    if token.slot is not None and token.type is not None:
        if token.type not in _SUPPORTED_SLOT_TYPES:
            blockers.append(f"slot type {token.type!r} has no current realizer")
    # Closed grammatical alternatives have an explicit domain even if
    # their category has no open-ended lexical generator.
    if token.slot is not None and token.cat is not None and token.lit is None:
        root = reg.root_sense(token.cat)
        if root not in _SUPPORTED_CATEGORY_ROOTS:
            blockers.append(
                f"category {token.cat!r} roots at unsupported sense {root!r}"
            )
    if token.common_noun_cat is not None:
        root = reg.root_sense(token.common_noun_cat)
        if root != "noun":
            blockers.append(
                f"common-noun category {token.common_noun_cat!r} roots at "
                f"unsupported sense {root!r}"
            )
    return blockers


def _generation_predicates(rule: PatternRule | AskRule) -> tuple[WherePredicate, ...]:
    """Reader predicates plus generator-only surface-quality constraints."""

    extra = rule.generation.where if isinstance(rule, AskRule) else rule.generation_where
    if isinstance(rule, PatternRule) and rule.comparison_where:
        extra = [*rule.comparison_where, *extra]
    if isinstance(rule, PatternRule) and (link := rule.object_from_rate):
        # In isolation there is no prior rate to supply a missing object.
        standalone = WherePredicate(bound_requires_category={
            "bound": link.predicate, "slot": link.predicate, "cat": link.standalone,
        })
        return (*rule.where, *extra, standalone)
    return (*rule.where, *extra)


def _where_blocker(rule: PatternRule) -> list[str]:
    blockers: list[str] = []
    for pred in _generation_predicates(rule):
        if (
            (pred.preceding_verb_category and rule.generation_context and rule.generation_context.host)
            or (pred.text_prefix_split and any(
                t.slot == pred.text_prefix_split.text and t.generation_name_tail
                for t in _flat_sentence(rule) or ()
            ))
            or pred.distinct is not None
            or pred.category_nonoverlap is not None
            or pred.category_contains is not None
            or pred.distinct_owner is not None
            or pred.distinct_from_owner is not None
            or pred.owner_matches is not None
            or pred.qualifier_matches is not None
            or pred.same_lemma is not None
            or pred.same_phrase is not None
            or pred.same_surface is not None
            or pred.same_number is not None
            or pred.same_category_membership is not None
            or pred.number_compatible is not None
            or pred.bound_requires_type is not None
            or pred.bound_requires_category is not None
            or pred.bound_rejects_category is not None
            or pred.category_requires_bound is not None
            or pred.unbound_requires_category is not None
            or pred.distinct_attribute is not None
            or pred.smaller_unit is not None
            or pred.fits_period is not None
            or pred.subset_counts is not None
            or pred.less_than is not None
            or pred.whole_product is not None
            or pred.whole_partition is not None
            or pred.bound_requires_form is not None
            or pred.polarity_compatible is not None
            or pred.proportional_delta_compatible is not None
            or pred.same_presence is not None
            or pred.mutually_exclusive is not None
            or pred.verb_role_compatible is not None
            or pred.verb_roles_compatible is not None
            or pred.measure_holder_compatible is not None
            or pred.partitive_compatible is not None
            or pred.attribute_compatible is not None
            or pred.modifier_host_compatible is not None
            or pred.adverb_verb_compatible is not None
            or pred.slot_not_category is not None
            or pred.absent is not None
            or pred.unbound is not None
            or pred.distinct_measure is not None
        ):
            continue
        # The schema already guarantees one active predicate. A newly
        # introduced reader predicate must report a blocker, not crash the
        # availability list because a second hand-maintained list missed it.
        kind = next(iter(pred.model_dump(exclude_none=True)))
        blockers.append(f"where predicate {kind!r} has no current realizer")
    return blockers


def _is_atomic_noun_surface(surface: str, reg: Registry) -> bool:
    """Single words or noun phrases explicitly supported by the reader."""
    if not surface:
        return False
    if not any(ch.isspace() for ch in surface):
        return True
    lemma = reg.plural_to_singular.get(surface, surface)
    entry = reg.lexicon.get(lemma)
    return bool(entry and entry.lexical_phrase and entry.senses == ["noun"])


def _cache_filler_domain(build):
    @wraps(build)
    def get(reg, *, stream=False, **kwargs):
        fingerprint = getattr(reg, "fingerprint", None)
        if not fingerprint:
            return list(build(reg, **kwargs))
        key = (fingerprint, build, tuple(sorted(kwargs.items())))
        local = catalogue_for(reg)
        if local is not None:
            cached = local.get(key)
            if cached is not None:
                return cached
            if stream:
                return build(reg, **kwargs)
            result = list(build(reg, **kwargs))
            local.put(key, result)
            return result
        with _CACHE_LOCK:
            if key in _FILLER_CACHE:
                _FILLER_CACHE.move_to_end(key)
                return _FILLER_CACHE[key]
        if stream:
            return build(reg, **kwargs)
        revision = getattr(reg, "_disk_revision", None)
        disk_key = (revision, build.__name__, key[-1])
        rows = disk_cache.get("domains", disk_key) if revision else None
        if rows is None:
            result = list(build(reg, **kwargs))
            if revision:
                disk_cache.put("domains", disk_key, [list(vars(f).values()) for f in result])
        else:
            result = [_Filler(*row) for row in rows]
        with _CACHE_LOCK:
            _FILLER_CACHE[key] = result
            _FILLER_CACHE.move_to_end(key)
            while len(_FILLER_CACHE) > _MAX_FILLER_CACHE_ENTRIES:
                _FILLER_CACHE.popitem(last=False)
        return result
    return get


@_cache_filler_domain
def _lexical_fillers(
    reg: Registry,
    *,
    sense: str | None = None,
    category: str | None = None,
    shared_singular: bool = False,
    bare_form: bool = False,
    finite_form: bool = False,
    present_participle: bool = False,
    past_participle: bool = False,
) -> list[_Filler]:
    out: list[_Filler] = []
    # A participle may instead be licensed by its verb lemma.
    indexed = category is not None and not past_participle and not exhaustive.get()
    surfaces = reg.lexical_surfaces.get(category, ()) if indexed else sorted(reg.lexicon)
    for surface in surfaces:
        entry = reg.lexicon[surface]
        if not surface:
            continue
        if category is not None and not reg.word_in_category(surface, category) and not (
            past_participle and category not in reg.surface_only_categories
            and reg.word_in_category(reg.verb_lemmas.get(surface, surface), category)
        ):
            continue
        if sense is not None and sense not in entry.senses:
            continue
        if any(ch.isspace() for ch in surface) and not (
            (sense == "preposition" and "preposition" in entry.senses)
            or entry.lexical_phrase
        ):
            # Explicit compound verb entries may use the ordinary auxiliary
            # condenser. Admit only forms that actually read as one verb;
            # an arbitrary multiword lexicon entry is not an atomic phrase.
            if entry.senses != ["verb"] or sense not in (None, "verb"):
                continue
            reading = analyze(surface, reg, tracing=False)
            if len(reading.units) != 1 or reading.units[0].sense() != "verb":
                continue
        if sense is not None and (
            surface in reg.numbers
            or surface in reg.fractions
            or (surface in reg.multipliers and not (sense == "verb" and bare_form))
        ):
            # Numeric readings normally win. A selected bare predicate
            # after an infinitive marker can instead denote a scaling act.
            continue
        if sense == "noun" and surface in reg.plural_to_singular:
            # Only propose a shared form on an explicit singular request.
            # The generated sentence must still license it on ordinary replay.
            if (not shared_singular or surface not in reg.shared_number_forms
                    or reg.word_in_category(surface, "invariant_unit_label")):
                continue
        identity = (
            reg.plural_to_singular.get(surface, surface)
            if sense == "noun"
            else (
                surface
                if sense in ("adjective", "adverb", "preposition")
                else reg.plural_to_singular.get(
                    surface, reg.verb_lemmas.get(surface, surface)
                )
            )
        )
        if bare_form and not is_bare_verb_form(surface, identity):
            continue
        if finite_form and not is_finite_verb_form(surface, identity, reg):
            continue
        # Mirror patterns._slot_ok's opt-in morphology exactly. These are
        # structural surface checks over pack-declared lemmas, not an English
        # word list, so newly added participles become generatable without a
        # second authoring mechanism.
        if present_participle and not (
            surface.endswith("ing") and surface != identity
        ):
            continue
        if past_participle and not is_past_participle_form(surface, identity, reg):
            continue
        number = entry.number_for_sense(sense)
        if sense == "pronoun":
            number = reg.pronoun_agreement(surface, number)
        if sense == "noun":
            number = number or "singular"
        out.append(
            _Filler(
                surface=(surface.title() if sense == "noun"
                         and reg.word_in_category(surface, "conventionally_capitalized_noun") else surface),
                identity=identity,
                number=number,
                kind=sense,
            )
        )
    return out


@_cache_filler_domain
def _plural_noun_fillers(reg: Registry) -> list[_Filler]:
    return [
        _Filler(surface=surface, identity=singular, number="plural")
        for surface, singular in sorted(reg.plural_to_singular.items())
        if _is_atomic_noun_surface(surface, reg)
    ]


def _number_fillers(reg: Registry) -> list[_Filler]:
    values = generation_counts(reg.numbers)
    return [
        _Filler(
            str(value),
            str(value),
            number="singular" if value == 1 else "plural",
            value=float(value),
        )
        for value in values
    ]


def _fraction_fillers(reg: Registry) -> list[_Filler]:
    """Realize complete fraction phrases from declared number morphology."""

    direct = [
        _Filler(
            surface,
            reg.fraction_plurals.get(surface, surface),
            number="singular",
            value=reg.fractions[surface],
        )
        for surface in sorted(reg.fractions)
        if (
            surface not in reg.fraction_plurals
            and not any(ch.isspace() for ch in surface)
        )
    ]
    counted = [
        _Filler(
            f"{count_surface} {plural}",
            singular,
            number="plural",
            value=scaled_fraction(value, reg.fractions[plural]),
        )
        for count_surface, value in sorted(reg.numbers.items())
        for plural, singular in sorted(reg.fraction_plurals.items())
        if (
            count_surface
            and not any(ch.isspace() for ch in count_surface)
            and float(value).is_integer()
            and value >= 0
            and value != 1
            and plural
            and not any(ch.isspace() for ch in plural)
            # Coin homographs need an explicit nonmoney partitive.
            and not reg.word_in_category(plural, "coin")
        )
    ]
    return direct + counted


@_cache_filler_domain
def _counted_fillers(reg: Registry, *, category: str | None = None) -> Iterable[_Filler]:
    """Compose declared integer counts with declared noun morphology."""

    counts = [
        int(filler.surface)
        for filler in _number_fillers(reg)
    ]
    noun_pairs = [
        (singular, plural)
        for singular, plural in sorted(reg.singular_to_plural.items())
        if (
            singular
            and plural
            and (category is None or reg.word_in_category(singular, category))
            and _is_atomic_noun_surface(singular, reg)
            and _is_atomic_noun_surface(plural, reg)
            and (entry := reg.lexicon.get(singular)) is not None
            and "noun" in entry.senses
        )
    ]
    for count in counts:
        for singular, plural in noun_pairs:
            if count == 1 and reg.lexicon[singular].number == "plural":
                continue
            noun_surface = singular if count == 1 else plural
            if reg.operators.get(noun_surface) == "*":
                # The ordinary number pass structurally folds
                # "COUNT MULTIPLICATION-MARKER" into one multiplier unit.
                # It can therefore never round-trip through a counted slot,
                # even when the marker is also a declared noun plural.
                continue
            yield _Filler(
                surface=f"{count} {noun_surface}",
                identity=singular,
                number="singular" if count == 1 else "plural",
                value=float(count),
            )
        for symbol, singular in sorted(reg.currencies.items()):
            if (
                not symbol
                or (category is not None and not reg.word_in_category(singular, category))
                or any(ch.isspace() for ch in symbol)
                or (entry := reg.lexicon.get(singular)) is None
                or "noun" not in entry.senses
            ):
                continue
            yield _Filler(
                surface=f"{symbol}{count}",
                identity=singular,
                number="singular" if count == 1 else "plural",
                value=float(count),
            )


def _elapsed_time_fillers(reg: Registry) -> list[_Filler]:
    units = _lexical_fillers(reg, sense="noun", category="duration_measure")
    singulars = sorted({u.surface for u in units if u.number == "singular"})
    plurals = sorted({u.surface for u in units if u.number == "plural"} |
                     {word for word, head in reg.plural_to_singular.items() if head in singulars})
    numbers = {f.surface: f.value for f in _number_fillers(reg)}
    numbers.update(reg.numbers)
    counted = [f"{word} {noun}" for word, value in sorted(numbers.items()) if value >= 0
               for noun in (singulars if value == 1 else plurals)]
    extents = {"none": [""], "counted": counted, "plural": plurals}
    fillers = []
    for prefix, shape, suffix in reg.elapsed_time_forms:
        for extent in extents[shape]:
            phrase = " ".join(part for part in (prefix, extent, suffix) if part)
            fillers.append(_Filler(phrase, phrase))
    return fillers


def _possessed_fillers(
    reg: Registry, fixtures: _Fixtures, *, category: str | None = None,
    counted_owners: list[str] | None = None, requested_number: str | None = None,
) -> list[_Filler]:
    """Inflect the possessed head independently of the owner's count."""

    possessive = reg.lexicon.get("'s")
    contractions = dict(reg.contractions)
    if (
        possessive is None
        or "possessive" not in possessive.senses
        or contractions.get("'s") != "'s"
    ):
        return []
    heads: dict[str, str] = {}
    for allow_polysemous in (False, True):
        for singular, entry in sorted(reg.lexicon.items()):
            if (
                not singular
                or (category is not None and not reg.word_in_category(singular, category))
                or not _is_atomic_noun_surface(singular, reg)
                or reg.plural_to_singular.get(singular, singular) != singular
            ):
                continue
            if not allow_polysemous:
                if (
                    "noun" not in entry.senses
                    or not (set(entry.senses) <= {"noun", "verb"})
                    or (singular.endswith("ing") and "verb" in entry.senses)
                    or bool(entry.verb and entry.verb.past_participle)
                ):
                    continue
            else:
                if (
                    "noun" not in entry.senses
                    or (singular.endswith("ing") and "verb" in entry.senses)
                    or bool(entry.verb and entry.verb.past_participle)
                ):
                    continue
            heads[singular] = singular
            plural = reg.singular_to_plural.get(singular)
            if plural and _is_atomic_noun_surface(plural, reg):
                heads[plural] = singular
        if heads:
            break
    owners = [_Filler(name, name.casefold()) for name in fixtures.names]
    if counted_owners:
        owners = []
        for surface in counted_owners:
            units = analyze(surface, reg, tracing=False).units
            if (len(units) == 1 and units[0].features.get("value_kind") == "count"
                    and units[0].features.get("value", 0) > 0):
                owners.append(_Filler(surface, _lemma_of(units[0]), value=units[0].features["value"]))
    return [
        _Filler(
            surface=f"{owner.surface}'s {head}",
            identity=singular,
            owner=owner.identity,
            value=owner.value,
            number=(requested_number if head in reg.shared_number_forms
                    else "singular" if head == singular else "plural"),
        )
        for owner in owners
        for head, singular in sorted(heads.items())
    ]


@_cache_filler_domain
def _qualified_heads(reg: Registry) -> list[_Filler]:
    """One ordered noun inventory shared by all modifier categories."""
    return [
        *_lexical_fillers(reg, sense="noun"),
        *(_Filler(surface, singular, number="plural", kind="noun")
          for surface, singular in sorted(reg.plural_to_singular.items())
          if _is_atomic_noun_surface(surface, reg)),
    ]


@_cache_filler_domain
def _qualified_fillers(
    reg: Registry, *, head_category: str | None = None,
    modifier_category: str | None = None, allow_grammatical: bool = False,
) -> Iterable[_Filler]:
    """Compose declared compatible modifiers with noun heads.

    ``type: qualified`` is structural: the ordinary analyzer must merge the
    phrase and retain its qualifier. Descriptive modifiers use the attribute
    compatibility table. An uncounted slot can instead declare a grammatical
    modifier category and the head category it modifies.
    """

    modifiers = [
        *_lexical_fillers(reg, sense="adjective"),
        *_lexical_fillers(reg, sense="noun"),
    ]
    heads = _qualified_heads(reg)
    # Filter independent axes before the compatibility cross product. This
    # preserves order and membership while keeping narrow qualified slots
    # from enumerating every modifier/head pair in the project.
    if modifier_category is not None:
        modifiers = [m for m in modifiers if reg.word_in_category(m.identity, modifier_category)]
    if head_category is not None:
        heads = [h for h in heads if reg.word_in_category(h.identity, head_category)]

    # Index each permitted head category once. Several modifiers can share a
    # compatibility route, and a head can have several surface forms.
    if (
        allow_grammatical and head_category and modifier_category
        and "grammatical_noun_modifier" in reg.cat_ancestors(modifier_category)
    ):
        routes = {modifier.identity: {head_category} for modifier in modifiers}
    else:
        routes = {
            modifier.identity: {
                noun_category
                for direct in reg.word_categories.get(modifier.identity, ())
                for category in reg.cat_ancestors(direct)
                for noun_category in reg.attribute_compatibility.get(category, ())
            }
            for modifier in modifiers
        }
    by_category = {
        category: {
            index for index, head in enumerate(heads)
            if reg.word_in_category(head.identity, category)
        }
        for category in set().union(*routes.values())
    }
    for modifier in modifiers:
        indices = set().union(*(by_category[cat] for cat in routes[modifier.identity]))
        for index in sorted(indices):
            head = heads[index]
            if (
                modifier.identity != head.identity
                and not reg.word_in_category(head.identity, modifier.identity)
            ):
                yield _Filler(
                    surface=f"{modifier.surface} {head.surface}",
                    identity=head.identity,
                    qualifier=modifier.identity,
                    number=head.number,
                    kind="noun",
                )


@_cache_filler_domain
def _counted_qualified_fillers(
    reg: Registry, *, head_category: str | None = None,
    modifier_category: str | None = None,
) -> Iterable[_Filler]:
    """Compose a positive count with one declared qualified noun class."""

    counts = [
        int(filler.value)
        for filler in _number_fillers(reg)
        if isinstance(filler.value, (int, float)) and filler.value > 0
    ]
    classes = sorted(
        {
            (filler.qualifier, filler.identity)
            for filler in _qualified_fillers(reg, head_category=head_category,
                                            modifier_category=modifier_category)
            if filler.qualifier is not None
        }
    )
    precardinal = {
        qualifier for qualifier, _ in classes
        if reg.word_in_category(qualifier, "precardinal_attribute")
    }
    supplemental = {
        qualifier for qualifier, _ in classes
        if reg.word_in_category(qualifier, "supplemental_amount_attribute")
    }
    symbols_by_unit: dict[str, str] = {}
    for symbol, unit in sorted(reg.currencies.items()):
        symbols_by_unit.setdefault(unit, symbol)
    noun_surfaces = {
        (identity, singular): surface
        for identity in {identity for _, identity in classes}
        for singular in (True, False)
        if not (singular and (entry := reg.lexicon.get(identity)) and entry.number == "plural")
        if (surface := identity if singular else reg.singular_to_plural.get(identity))
        and _is_atomic_noun_surface(surface, reg)
    }
    for count in counts:
        for qualifier, identity in classes:
            surface = noun_surfaces.get((identity, count == 1))
            if not surface:
                continue
            symbol = symbols_by_unit.get(identity) if qualifier in supplemental else None
            # A symbolic amount keeps the currency identity separate from a
            # following nominal target, including multiword denominations.
            # Otherwise a qualified amount can read as a count of that target.
            if symbol is not None:
                phrase = f"{qualifier} {symbol}{count}"
            elif qualifier in precardinal:
                phrase = f"{qualifier} {count} {surface}"
            else:
                phrase = f"{count} {qualifier} {surface}"
            yield _Filler(
                surface=phrase,
                identity=identity,
                qualifier=qualifier,
                number="singular" if count == 1 else "plural",
                kind="noun",
                value=float(count),
            )


def _measure_holder_pairs(nouns, reg):
    """Prune only impossible holder categories, preserving the original order."""
    # Registries exposing only pairwise compatibility cannot prune candidates.
    if exhaustive.get() or not hasattr(reg, "holder_categories"):
        return [(m, h) for m in nouns if reg.measure_has_holder_boundary(m.identity)
                for h in nouns if m.identity != h.identity
                and reg.measure_applies_to_holder(m.identity, h.identity)]
    holders = {}
    pairs = []
    for measure in nouns:
        categories = reg.holder_categories(measure.identity)
        if not categories:
            continue
        for category in categories:
            if category not in holders:
                holders[category] = {
                    i for i, h in enumerate(nouns)
                    if reg.word_in_category(reg.plural_to_singular.get(h.identity, h.identity), category)
                }
        for index in sorted(set().union(*(holders[c] for c in categories))):
            holder = nouns[index]
            if measure.identity != holder.identity and reg.measure_applies_to_holder(
                measure.identity, holder.identity
            ):
                pairs.append((measure, holder))
    return pairs


@_cache_filler_domain
def _attributive_counted_fillers(
    reg: Registry, *, head_category: str | None = None, modifier_category: str | None = None,
) -> Iterable[_Filler]:
    """Compose numeric hyphen modifiers from declared measure/holder pairs."""

    counts = [
        int(filler.value)
        for filler in _number_fillers(reg)
        if isinstance(filler.value, (int, float)) and filler.value > 0
    ]
    local = catalogue_for(reg)
    pairs = local.get(_measure_holder_pairs) if local is not None else None
    if pairs is None:
        pairs = _measure_holder_pairs(_lexical_fillers(reg, sense="noun"), reg)
        if local is not None:
            local.put(_measure_holder_pairs, pairs)
    if head_category or modifier_category:
        pairs = [(measure, holder) for measure, holder in pairs
                 if (not head_category or reg.word_in_category(holder.identity, head_category))
                 and (not modifier_category or reg.word_in_category(measure.identity, modifier_category))]
    for count in counts:
        for measure, holder in pairs:
            yield _Filler(
                surface=f"{count}-{measure.surface} {holder.surface}",
                identity=holder.identity,
                qualifier=measure.identity,
                number=holder.number,
                kind="noun",
                value=float(count),
            )
            lexicon = getattr(reg, "lexicon", None)
            entry = lexicon.get(holder.identity) if lexicon is not None else None
            if (
                entry is not None
                and entry.plural
                and entry.plural != holder.surface
            ):
                yield _Filler(
                    surface=f"{count}-{measure.surface} {entry.plural}",
                    identity=holder.identity,
                    qualifier=measure.identity,
                    number="plural",
                    kind="noun",
                    value=float(count),
                )


def _phrase_domain(token: MatchToken, reg: Registry, fixtures: _Fixtures) -> list[_Filler]:
    """Build finite phrase choices, preserving modifiers in the identity.

    Analyze the phrase in isolation for planning only. Strict round trips
    check the full sentence and the precise target binding again.
    """
    spec = token.generation_phrase
    assert spec is not None
    domains = []
    size = 1
    for part in spec.parts:
        if part.names:
            options = list(fixtures.names_for(part.names))
        elif part.cat:
            options = [item.surface for item in _domain(
                MatchToken(slot="part", cat=part.cat), reg, fixtures,
            ) if not part.forms or item.surface in part.forms]
            if part.number:
                heads = dict.fromkeys(reg.plural_to_singular.get(word, word) for word in options)
                options = (list(heads) if part.number == "singular" else
                           [reg.singular_to_plural[h] for h in heads if h in reg.singular_to_plural])
        else:
            options = list(part.forms or ())
        if not options:
            return []
        if part.optional:
            options.append("")
        size *= len(options)
        if size > 512:
            raise GenerationError("phrase domain exceeds 512 combinations, narrow its parts")
        domains.append(options)
    fillers = []
    for words in product(*domains):
        surface = " ".join(filter(None, words))
        if spec.indefinite:
            article = _expected_indefinite_article(_Filler(surface, surface), reg)
            if article is None:
                continue
            surface = f"{article} {surface}"
        reading = analyze(surface, reg, tracing=False)
        if any(unit.features.get("unknown") for unit in reading.units):
            continue
        identity = _canonical_phrase(tuple(reading.units))
        if identity:
            fillers.append(_Filler(surface, identity, kind="phrase"))
    if spec.list_sizes:
        # Enumerate lexical identities once, even when a domain contains
        # inflectional variants of the same member.
        unique = {item.identity: item for item in fillers}
        if sum(comb(len(unique), n) for n in spec.list_sizes) > 512:
            raise GenerationError("enumeration domain exceeds 512 combinations")
        return [
            _Filler(", ".join(x.surface for x in group), ", ".join(x.identity for x in group),
                    kind="enumeration", number="plural", value=len(group))
            for n in spec.list_sizes if n <= len(unique)
            for group in combinations(unique.values(), n)
        ]
    return fillers


def _enumeration_domain(token: MatchToken, reg: Registry, fixtures: _Fixtures) -> list[_Filler]:
    """Sample complete typed lists. A repeated measurement is not a repeated individual."""
    spec = token.generation_enumeration
    assert spec and token.enumeration_cat
    pool = fixtures.names_for(spec.names) if spec.names else spec.members
    cardinality = len(pool) + (spec.size - 1 if spec.shared_unit else 0)
    if comb(cardinality, spec.size) > 512:
        raise GenerationError("enumeration domain exceeds 512 combinations")
    selections = combinations_with_replacement if spec.shared_unit else combinations
    joins = sorted(reg.cat_members_deep("holder_list_conjunction"))
    domain = []
    for parts in selections(pool, spec.size):
        for join in joins:
            surface = f"{', '.join(parts[:-1])} {join} {parts[-1]}"
            if spec.shared_unit:
                surface += " " + spec.shared_unit
            units = analyze(surface, reg, tracing=False).units
            names = _category_enumeration(
                units, token.enumeration_cat, reg, counted=token.enumeration_counted,
                qualified=token.enumeration_qualified, shared_unit=token.enumeration_shared_unit,
            )
            if not names or len(names) != spec.size or (
                    token.enumeration_distinct_heads and len(set(names)) != len(names)):
                continue
            if not spec.shared_unit:
                identities = {
                    (_lemma_of(u).casefold(), u.features.get("qualifier"))
                    for u in units if u.sense() not in SKIPPABLE_SENSES and u.sense() != "conjunction"
                }
                if len(identities) != spec.size:
                    continue
            domain.append(_Filler(surface, surface.casefold(), number="plural", value=spec.size))
    return domain


def _raw_domain(
    token: MatchToken, reg: Registry, fixtures: _Fixtures, *, stream: bool = False,
) -> Iterable[_Filler]:
    singular = (token.number or token.generation_number) == "singular"
    if token.lit is not None:
        if token.generation_number:
            return [_Filler(option, option, number=reg.lexicon[option].number)
                    for option in token.lit_options if option in reg.lexicon]
        return [_Filler(option, option) for option in token.lit_options]
    if token.opt is not None or token.slot is None:
        return []
    if token.generation_phrase:
        return _phrase_domain(token, reg, fixtures)
    if token.elapsed_time:
        return _elapsed_time_fillers(reg)
    if token.generation_enumeration:
        return _enumeration_domain(token, reg, fixtures)
    if token.generation_name_tail:
        return [
            _Filler(f"{owner} {tail}", f"{owner} {tail}".casefold(), owner=owner.casefold())
            for owner in fixtures.names for tail in fixtures.values_for("name_tail")
        ]
    if token.generation_name_pair:
        return [
            _Filler(surface, surface.casefold(), number="plural")
            for join in sorted(reg.cat_members_deep("holder_list_conjunction"))
            for first in fixtures.names
            for second in fixtures.names
            if first.casefold() != second.casefold()
            for surface in [f"{first} {join} {second}"]
        ]
    if token.cat is not None:
        if token.attributive_counted:
            if exhaustive.get():
                return [f for f in _attributive_counted_fillers(reg)
                        if reg.word_in_category(f.identity, token.cat)]
            return _attributive_counted_fillers(reg, head_category=token.cat, stream=stream)
        if token.counted and token.qualified:
            modifier = token.generation_qualifier_cat or token.qualifier_cat
            # The noun-compound fallback depends on emptiness of the entire raw domain.
            fallback = modifier and reg.root_sense(modifier) == "noun"
            fillers = _counted_qualified_fillers(
                reg, head_category=token.cat, modifier_category=modifier, stream=stream and not fallback,
            )
            if not fallback or fillers:
                return fillers
            # An unhyphenated measure compound counts the modifier, not
            # the head. Reuse only declared measure/holder combinations.
            if exhaustive.get():
                pairs = (f for f in _attributive_counted_fillers(reg)
                         if reg.word_in_category(f.identity, token.cat)
                         and reg.word_in_category(f.qualifier or "", modifier))
            else:
                pairs = _attributive_counted_fillers(
                    reg, head_category=token.cat, modifier_category=modifier, stream=stream,
                )
            return [replace(f, surface=f.surface.replace("-", " ", 1)) for f in pairs]
        if token.counted:
            return _counted_fillers(reg, category=token.cat, stream=stream)
        if token.possessed:
            return _possessed_fillers(reg, fixtures, category=token.cat,
                                      counted_owners=token.generation_counted_owners,
                                      requested_number=token.number or token.generation_number)
        if token.qualified:
            return _qualified_fillers(
                reg, head_category=token.cat, modifier_category=token.generation_qualifier_cat or token.qualifier_cat,
                allow_grammatical=token.uncounted, stream=stream,
            )
        root = reg.root_sense(token.cat)
        if "numeric_index_head" in reg.cat_ancestors(token.cat):
            # Mirror the reader's trailing index: it identifies a collection,
            # rather than quantifying that collection or its following members.
            return [
                _Filler(
                    surface=f"{head.surface} {index.surface}",
                    identity=head.identity,
                    number="singular",
                    kind="noun",
                    label=index.surface,
                )
                for head in _lexical_fillers(reg, sense="noun", category=token.cat)
                for index in _number_fillers(reg)
                if index.value is not None and index.value > 0
            ]
        if root == "noun" and (
            token.number == "plural" or token.generation_number == "plural"
            or token.generation_all_numbers
        ):
            plural_fillers = [
                _Filler(
                    surface=(surface.title() if reg.word_in_category(singular, "conventionally_capitalized_noun")
                             else surface),
                    identity=singular,
                    number="plural",
                )
                for surface, singular in sorted(
                    reg.plural_to_singular.items()
                )
                if surface
                and _is_atomic_noun_surface(surface, reg)
                and (reg.word_in_category(singular, token.cat)
                     or reg.word_in_category(surface, token.cat))
            ]
            # Some nouns declare plural number directly, without a singular
            # entry that lists them as an inflection. _qualify_domain applies
            # the slot's number constraint to both sources.
            return [
                *_lexical_fillers(
                    reg,
                    sense=root,
                    category=token.cat,
                    bare_form=token.bare_form,
                    finite_form=token.finite_form,
                    present_participle=token.present_participle,
                    past_participle=token.past_participle,
                ),
                *plural_fillers,
            ]
        return _lexical_fillers(
            reg,
            sense=root,
            shared_singular=singular and root == "noun",
            category=token.cat,
            bare_form=token.bare_form,
            finite_form=token.finite_form,
            present_participle=token.present_participle,
            past_participle=token.past_participle,
        )

    slot_type = token.type
    if slot_type in {"name", "proper_name"} or token.generation_names:
        return [
            _Filler(
                name, name.casefold(), number="plural" if token.plural_class else "singular", kind="name"
            )
            for name in fixtures.names_for(token.generation_names)
            if not token.plural_class or _naive_singular(name.casefold()) != name.casefold()
        ]
    if slot_type == "entity":
        return [
            *[
                _Filler(
                    name, name.casefold(), number="singular", kind="name"
                )
                for name in fixtures.names
            ],
            *_lexical_fillers(reg, sense="noun", shared_singular=singular),
        ]
    if slot_type in {"noun", "common_noun"}:
        return _lexical_fillers(reg, sense="noun", shared_singular=singular)
    if slot_type in {"plural", "bare_plural", "generic_plural"}:
        return _plural_noun_fillers(reg)
    if slot_type == "counted":
        return _counted_fillers(reg, stream=stream)
    if slot_type == "possessed":
        return _possessed_fillers(reg, fixtures, requested_number=token.number or token.generation_number)
    if slot_type == "qualified":
        return (
            _attributive_counted_fillers(reg, stream=stream)
            if token.attributive_counted
            else _qualified_fillers(reg, modifier_category=token.generation_qualifier_cat, stream=stream)
        )
    if slot_type == "auxiliary":
        return _lexical_fillers(reg, sense="auxiliary")
    if slot_type == "pronoun":
        return _lexical_fillers(reg, sense="pronoun")
    if slot_type == "modal":
        return _lexical_fillers(reg, sense="modal")
    if slot_type == "future_modal":
        # The matcher contract is the union of ordinary factual auxiliaries
        # and the pack-declared future/conditional modal subset. Keeping the
        # realizer on the same union prevents generation from silently
        # exercising only will/would questions.
        return [
            *_lexical_fillers(reg, sense="auxiliary"),
            *_lexical_fillers(
                reg,
                sense="modal",
                category="future_modal",
            ),
        ]
    if slot_type == "verb":
        return _lexical_fillers(
            reg,
            sense="verb",
            bare_form=token.bare_form,
            finite_form=token.finite_form,
            present_participle=token.present_participle,
            past_participle=token.past_participle,
        )
    if slot_type == "nonstate_verb":
        return [
            filler
            for filler in _lexical_fillers(reg, sense="verb")
            if not reg.word_in_category(filler.surface, "non_event_verb")
            and not reg.word_in_category(filler.identity, "non_event_verb")
        ]
    if slot_type == "adjective":
        return [
            filler
            for filler in _lexical_fillers(reg, sense="adjective")
            if not reg.word_in_category(filler.identity, "attributive_only_adjective")
        ]
    if slot_type == "preposition":
        return _lexical_fillers(reg, sense="preposition")
    if slot_type == "word":
        return _lexical_fillers(reg)
    if slot_type == "number":
        if token.generation_currency_symbol:
            # A condensed monetary amount retains value_kind=count.
            return _counted_fillers(reg, category="currency_unit")
        if token.word_form:
            return [
                _Filler(
                    surface,
                    surface,
                    number="singular" if float(value) == 1.0 else "plural",
                    value=float(value),
                )
                for surface, value in sorted(reg.numbers.items())
                if float(value).is_integer()
                and value >= 0
                and not any(ch.isspace() for ch in surface)
            ]
        fillers = _number_fillers(reg)
        # A bounded numeric slot may sit wholly outside the small lexical
        # number inventory (calendar years are the first example). Include
        # its authored endpoints as deterministic generation witnesses; the
        # ordinary qualifier below still enforces the complete interval.
        endpoints = {
            value
            for value in (token.value_min, token.value_max)
            if value is not None
            and (not token.integer or float(value).is_integer())
        }
        for value in sorted(endpoints):
            rendered = (
                str(int(value)) if float(value).is_integer() else str(value)
            )
            fillers.append(
                _Filler(
                    rendered,
                    rendered,
                    number="singular" if float(value) == 1.0 else "plural",
                    value=float(value),
                )
            )
        return fillers
    if slot_type == "fraction":
        return _fraction_fillers(reg)
    if slot_type == "ratio":
        return [
            *(_Filler(surface, surface, value=float(value))
              for surface, value in sorted(reg.multipliers.items())
              if not any(ch.isspace() for ch in surface)),
            *_fraction_fillers(reg),
        ]
    if slot_type == "multiplier":
        return [
            _Filler(surface, surface)
            for surface in sorted(reg.multipliers)
            if not any(ch.isspace() for ch in surface)
        ]
    if slot_type == "nonunit_multiplier":
        return [
            _Filler(surface, surface)
            for surface, value in sorted(reg.multipliers.items())
            if not any(ch.isspace() for ch in surface)
            and float(value) != 1.0
        ]
    if slot_type == "percent":
        return [
            _Filler(f"{filler.surface}%", f"{filler.identity}%")
            for filler in _number_fillers(reg)
        ]
    if slot_type == "scale_label":
        # Contextual: only an ordered assessment and its boundary preposition
        # license this label. The ordinary full-sentence read checks both.
        return [
            _Filler(s, s, kind=slot_type)
            for s in fixtures.values_for(slot_type)
            if len(s) == 1 and s.isalpha() and s.isupper()
        ]
    expected_value_kind = {
        "ordinal": "ordinal",
        "date": "date",
        "point": "tuple",
        "formula": "formula",
    }.get(slot_type)
    if expected_value_kind is not None:
        fillers: list[_Filler] = []
        for surface in fixtures.values_for(slot_type):
            reading = analyze(surface, reg, tracing=False)
            if len(reading.units) != 1:
                continue
            unit = reading.units[0]
            if unit.features.get("value_kind") != expected_value_kind:
                continue
            fillers.append(
                _Filler(
                    surface=surface,
                    identity=str(
                        unit.features.get("components")
                        or unit.features.get("fold")
                        or surface.casefold()
                    ),
                    kind=slot_type,
                    value=unit.features.get("value") if slot_type == "ordinal" else None,
                )
            )
        return fillers
    return []


def _expected_indefinite_article(
    following: _Filler,
    reg: Registry,
) -> str | None:
    """Choose the English indefinite allomorph for one generated surface.

    The ordinary spelling heuristic is grammar, while pronunciation exceptions
    remain pack data.  Returning ``None`` leaves non-alphabetic surfaces alone
    rather than pretending their spoken form is known.
    """

    if _filler_in_category(following, "indefinite_an_exception", reg):
        return "an"
    if _filler_in_category(following, "indefinite_a_exception", reg):
        return "a"
    onset = following.surface.split()[0].split("-")[0].casefold()
    if reg.attribute_value(onset, "consonant_onset"):
        return "a"
    initial = next(
        (char.casefold() for char in following.surface if char.isalpha()),
        None,
    )
    # The spoken numeral controls an article before a percentage. Its
    # semantic value may be a ratio or absent from a lexical filler.
    numeric = following.value
    if onset.isdecimal() and len(onset) < 16:
        numeric = int(onset)
    elif following.surface.endswith("%") and following.surface[:-1].isdecimal():
        numeric = int(following.surface[:-1])
    if (initial is None or following.surface[:1].isdigit()) and isinstance(numeric, (int, float)):
        val = abs(int(numeric)) if float(numeric).is_integer() else None
        if val is not None:
            word = next(
                (
                    surf
                    for surf, num in sorted(reg.numbers.items())
                    if float(num) == float(val) and surf.isalpha()
                ),
                None,
            )
            if word is None and val >= 20:
                lead = (val // 10) * 10 if val < 100 else int(str(val)[0])
                word = next(
                    (
                        surf
                        for surf, num in sorted(reg.numbers.items())
                        if float(num) == float(lead) and surf.isalpha()
                    ),
                    None,
                )
            if word:
                if reg.attribute_value(word, "consonant_onset") or reg.word_in_category(word, "indefinite_a_exception"):
                    return "a"
                if reg.word_in_category(word, "indefinite_an_exception"):
                    return "an"
                initial = word[0].casefold()
    if initial is None:
        return None
    return "an" if initial in "aeiou" else "a"


def indefinite_article_for_surface(surface: str, reg: Registry) -> str | None:
    """Use the ordinary filler agreement for already realised notation."""
    first = surface.strip().partition(" ")[0].lstrip("$")
    if not first:
        return None
    word = first.casefold()
    filler = _Filler(
        first, reg.plural_to_singular.get(word, word),
        value=int(first) if first.isdecimal() and len(first) < 16 else None,
    )
    return _expected_indefinite_article(filler, reg)


def _qualify_domain(
    token: MatchToken,
    fillers: list[_Filler],
    reg: Registry,
    *,
    enforce_common_noun_cat: bool = True,
) -> list[_Filler]:
    """Apply structural token qualifiers to an already selected word domain."""

    if enforce_common_noun_cat and token.common_noun_cat is not None:
        fillers = [
            filler
            for filler in fillers
            if filler.kind != "noun"
            or _filler_in_category(filler, token.common_noun_cat, reg)
        ]
    if token.qualifier_cat is not None:
        from ..kernel.reporting_periods import compatible_period_modifier
        fillers = [
            filler
            for filler in fillers
            if filler.qualifier is not None
            and reg.word_in_category(filler.qualifier, token.qualifier_cat)
            and (token.counted or compatible_period_modifier(filler.qualifier, filler.identity, reg))
        ]
    if token.single_word:
        fillers = [
            filler
            for filler in fillers
            if not any(ch.isspace() for ch in filler.surface)
        ]
    if token.fraction_within_whole:
        fillers = [
            filler
            for filler in fillers
            if isinstance(filler.value, (int, float))
            and 0.0 <= float(filler.value) <= 1.0
        ]
    if token.fraction_proper or token.generation_proper_fraction:
        fillers = [
            filler
            for filler in fillers
            if isinstance(filler.value, (int, float))
            and 0.0 < float(filler.value) < 1.0
        ]
    if token.multiplier_cat:
        fillers = [f for f in fillers if f.surface not in reg.multipliers
                   or reg.word_in_category(f.surface, token.multiplier_cat)]
    if token.word_fraction_within_whole:
        # `_fraction_fillers` realizes word fractions, never percentages.
        # Percentage input remains matcher-valid above one, and multiplier
        # realizations of `type: ratio` remain unrestricted, while generated
        # word-fraction comparisons use a natural magnitude.
        fillers = [
            filler
            for filler in fillers
            if (token.type == "ratio" and filler.surface in reg.multipliers)
            or (
                isinstance(filler.value, (int, float))
                and 0.0 <= float(filler.value) <= 1.0
            )
        ]
    if token.fraction_positive or token.generation_positive_fraction:
        fillers = [
            filler
            for filler in fillers
            if isinstance(filler.value, (int, float))
            and float(filler.value) > 0.0
        ]
    if token.value_positive or token.generation_positive_count:
        fillers = [filler for filler in fillers
                   if isinstance(filler.value, (int, float))
                   and 0 < float(filler.value) < float("inf")]
    if token.value_min is not None:
        fillers = [
            filler
            for filler in fillers
            if isinstance(filler.value, (int, float))
            and float(filler.value) >= token.value_min
        ]
    if token.value_max is not None:
        fillers = [
            filler
            for filler in fillers
            if isinstance(filler.value, (int, float))
            and float(filler.value) <= token.value_max
        ]
    if token.generation_explicit_unit_fraction or token.explicit_unit_fraction:
        unit_surface = min(
            surface
            for surface, value in reg.numbers.items()
            if float(value) == 1.0 and not any(ch.isspace() for ch in surface)
        )
        expanded: list[_Filler] = []
        for filler in fillers:
            if (
                filler.number == "singular"
                and not any(ch.isspace() or ch == "-" for ch in filler.surface)
            ):
                if reg.word_in_category(
                    filler.surface.casefold(), "bare_pre_determiner_fraction"
                ):
                    expanded.append(filler)
                expanded.append(
                    _Filler(
                        surface=f"{unit_surface} {filler.surface}",
                        identity=filler.identity,
                        number=filler.number,
                        value=filler.value,
                    )
                )
            else:
                expanded.append(filler)
        fillers = expanded
    if token.referential or token.generation_referential:
        articles = [
            filler.surface
            for filler in _lexical_fillers(
                reg, sense="article", category="definite_article"
            )
        ]
        referential: list[_Filler] = []
        for filler in fillers:
            entry = reg.lexicon.get(filler.identity)
            is_noun = entry is not None and "noun" in entry.senses or filler.kind == "ordinal"
            if not is_noun or filler.owner is not None:
                referential.append(filler)
                continue
            # A possessive determiner may license the bare head. The
            # constraint filter keeps this variant only when the immediately
            # preceding chosen filler is such a determiner.
            referential.append(
                _Filler(
                    surface=filler.surface,
                    identity=filler.identity,
                    owner=filler.owner,
                    number=filler.number,
                    label=filler.label,
                    qualifier=filler.qualifier,
                    reference_form="bare",
                    kind=filler.kind,
                    value=filler.value,
                )
            )
            if token.blocks_skipped == "definite_article" or (
                token.generation_indefinite
                and not (filler.qualifier and reg.word_in_category(
                    filler.qualifier, "definite_only_qualifier"
                ))
            ):
                if filler.surface[:1].isalpha() or filler.kind == "ordinal":
                    indef = _expected_indefinite_article(filler, reg)
                    if indef is not None:
                        referential.append(
                            _Filler(
                                surface=f"{indef} {filler.surface}",
                                identity=filler.identity,
                                owner=filler.owner,
                                number=filler.number,
                                label=filler.label,
                                qualifier=filler.qualifier,
                                reference_form="definite",
                                kind=filler.kind,
                                value=filler.value,
                            )
                        )
            elif token.blocks_skipped != "article":
                referential.extend(
                    _Filler(
                        surface=f"{article} {filler.surface}",
                        identity=filler.identity,
                        owner=filler.owner,
                        number=filler.number,
                        label=filler.label,
                        qualifier=filler.qualifier,
                        reference_form="definite",
                        kind=filler.kind,
                        value=filler.value,
                    )
                    for article in articles
                )
        fillers = referential
    if token.determinerless_category is not None:
        fillers = [
            filler
            for filler in fillers
            if not (
                _filler_in_category(
                    filler, token.determinerless_category, reg
                )
                or (
                    filler.qualifier is not None
                    and reg.word_in_category(
                        filler.qualifier, token.determinerless_category
                    )
                )
            )
            or filler.reference_form in {None, "bare"}
        ]
    if token.article_on_qualifier:
        fillers = [f if f.surface.startswith(f.qualifier + " ") else
                   replace(f, surface=f"{f.qualifier} {f.surface.replace(f.qualifier + ' ', '', 1)}")
                   for f in fillers if f.qualifier]
    if token.attributive_unit:
        fillers = [
            replace(f, surface=(f"{int(f.value)}-{f.qualifier} {f.identity}" if f.qualifier
                                else f"{int(f.value)}-{f.identity}"), number="singular")
            for f in fillers if f.value is not None and f.value.is_integer()
        ]
    if token.count_noun:
        fillers = [f for f in fillers if f.identity in reg.singular_to_plural]
    number = token.number or token.generation_number
    if number is None:
        return fillers
    return [filler for filler in fillers if filler.number == number]


def _can_stream(token: MatchToken) -> bool:
    # Explicit forms may add candidates after inspecting the entire raw list.
    return bool(not exhaustive.get() and not token.generation_forms and (
        token.counted or token.qualified or token.attributive_counted
        or token.type in {"counted", "qualified"}
    ))


def _eligible_fillers(token, reg, fixtures):
    for batch in batched(_raw_domain(token, reg, fixtures, stream=True), 64):
        yield from _finish_domain(token, reg, list(batch), False)


def _domain(
    token: MatchToken,
    reg: Registry,
    fixtures: _Fixtures,
    *,
    include_entity_plurals: bool = False,
    witness_only: bool = False,
) -> list[_Filler]:
    witness_only = witness_only and not include_entity_plurals and _can_stream(token)
    include_entity_plurals = include_entity_plurals and token.type == "entity"
    key = (
        reg.fingerprint,
        fixtures.cache_key,
        include_entity_plurals, witness_only,
        # Slot names and sentence positioning affect matching, not fillers.
        token.model_dump_json(
            exclude_none=True,
            exclude={"slot", "at_start", "consume_skipped"},
        ),
    )
    local = catalogue_for(reg)
    if local is not None:
        cached = local.get(key)
    else:
        with _CACHE_LOCK:
            cached = _DOMAIN_CACHE.get(key)
            if cached is not None:
                _DOMAIN_CACHE.move_to_end(key)
    if cached is not None:
        return cached
    if witness_only:
        first = next(_eligible_fillers(token, reg, fixtures), None)
        domain = [] if first is None else [first]
    else:
        domain = _finish_domain(token, reg, _raw_domain(token, reg, fixtures), include_entity_plurals)
    if local is not None:
        local.put(key, domain)
        return domain
    with _CACHE_LOCK:
        _DOMAIN_CACHE[key] = domain
        _DOMAIN_CACHE.move_to_end(key)
        while len(_DOMAIN_CACHE) > _MAX_DOMAIN_CACHE_ENTRIES:
            _DOMAIN_CACHE.popitem(last=False)
    return domain


def _finish_domain(token, reg, fillers, include_entity_plurals):
    """Apply the same morphology, scope and surface filters to every batch."""
    if token.generation_forms and token.type in {"number", "fraction", "percent", "ratio"}:
        # Realize only declared numeric forms, without enlarging the
        # default domain. Percentages carry their arithmetic proportion.
        fillers = list(fillers)
        known = {f.surface for f in fillers}
        for form in token.generation_forms:
            if form in known:
                continue
            if token.type == "number" and not token.word_form and form.isdecimal():
                fillers.append(_Filler(form, form, number="singular" if int(form) == 1 else "plural",
                                       value=float(form)))
            elif token.type in {"fraction", "ratio", "percent"} and form.endswith("%") and form[:-1].isdecimal():
                fillers.append(_Filler(form, form, value=int(form[:-1]) / 100))
    if token.generation_forms:
        fillers = list(fillers)
        existing = {f.surface for f in fillers}
        for surface in token.generation_forms:
            if surface in existing:
                continue
            if token.cat and token.bare and surface.casefold() in existing:
                # Capitalization can keep a named unit separate from a preceding
                # count. Retain the licensed filler and recheck the full reading.
                fillers.extend([replace(item, surface=surface) for item in fillers
                                if item.surface == surface.casefold()])
            elif token.type == "number" and surface in reg.numbers:
                value = float(reg.numbers[surface])
                fillers.append(_Filler(surface, surface, value=value,
                                       number="singular" if value == 1 else "plural"))
            elif " " in surface and not token.span:
                # Compounds are sampled only when the ordinary condenser
                # produces one unit satisfying the original slot contract.
                units = analyze(surface, reg, tracing=False).units
                if (len(units) == 3 and token.counted and token.qualified
                        and token.cat and token.qualifier_cat
                        and units[0].features.get("value_kind") == "count"
                        and reg.word_in_category(_lemma_of(units[1]), token.qualifier_cat)
                        and reg.word_in_category(_lemma_of(units[2]), token.cat)):
                    # Some measures condense only in a governing construction.
                    # Verify category and agreement now, then require the
                    # exact compound to occupy one slot in the full reading.
                    count = units[0].features["value"]
                    number = "singular" if count == 1 else "plural"
                    if count > 0 and units[2].features.get("number") == number:
                        fillers.append(_Filler(
                            surface, _lemma_of(units[2]), number=number, value=count,
                            qualifier=_lemma_of(units[1]), kind="noun",
                        ))
                elif len(units) == 1 and _slot_ok(units[0], token, reg):
                    unit = units[0]
                    fillers.append(_Filler(
                        surface, _lemma_of(unit), number=unit.features.get("number"),
                        label=unit.features.get("label"),
                        qualifier=unit.features.get("qualifier"), kind=unit.sense(),
                        value=unit.features.get("value"),
                    ))
    if include_entity_plurals:
        fillers = [*fillers, *(replace(filler, kind="noun") for filler in _plural_noun_fillers(reg))]
    if token.generation_word_count:
        words = {}
        for surface, value in sorted(reg.numbers.items()):
            if surface.isalpha():
                words.setdefault(value, surface)
        fillers = [
            replace(filler, surface=f"{words[filler.value]} {noun}")
            for filler in fillers
            for count, _, noun in [filler.surface.partition(" ")]
            if count.isdecimal() and noun and filler.value in words
        ]
    domain = _qualify_domain(token, fillers, reg)
    if token.generation_currency_symbol:
        domain = [
            item for item in domain
            if any(symbol and item.surface.startswith(symbol) and item.identity == unit
                   for symbol, unit in reg.currencies.items())
        ]
    if token.simple_tense:
        domain = [item for item in domain if matches_simple_tense(token, item.surface, reg)]
    if token.singular_finite:
        domain = [item for item in domain if is_singular_finite_form(item.surface, item.identity, reg)]
    if token.generation_forms:
        # A preferred lexical form can acquire an article during realization.
        # Match the exact inflected head, never the lemma of a different form.
        domain = [
            item for item in domain
            if item.surface in token.generation_forms
            or (token.attributive_unit and item.surface.replace("-", " ", 1) in token.generation_forms)
            or (token.possessed and item.owner and item.surface.split()[-1] in token.generation_forms)
            or (item.reference_form == "definite"
                and item.surface.partition(" ")[2] in token.generation_forms)
        ]
    return domain


def _locked_number_fillers(
    token: MatchToken, surface: str | None, reg: Registry,
) -> list[_Filler]:
    """Supply an explicit numeric lock beyond the bounded sampling fixtures."""
    if token.type != "number" or surface is None:
        return []
    try:
        value = float(surface)
    except ValueError:
        return []
    rendered = str(int(value)) if value.is_integer() else str(value)
    return _qualify_domain(token, [
        _Filler(rendered, rendered, number="singular" if value == 1.0 else "plural", value=value)
    ], reg)


def _broader_lexical_domain(
    token: MatchToken,
    reg: Registry,
    fixtures: _Fixtures,
) -> tuple[list[_Filler], str, str] | None:
    """Return a structurally compatible domain beyond one lexical gate.

    Boundary generation widens category-gated slots only to the category's
    declared root sense. It never crosses part of speech, invents vocabulary,
    or discards counted/possessed/number/referential morphology. Two narrow
    typed subsets have equally explicit parents: ``nonstate_verb`` widens to
    ``verb`` and ``future_modal`` widens to ``modal``.
    """

    key = (
        reg.fingerprint,
        fixtures.cache_key,
        token.model_dump_json(exclude_none=True),
    )
    with _CACHE_LOCK:
        if key in _BOUNDARY_DOMAIN_CACHE:
            cached = _BOUNDARY_DOMAIN_CACHE[key]
            _BOUNDARY_DOMAIN_CACHE.move_to_end(key)
            return cached

    requirement: str
    broader_domain: str
    fillers: list[_Filler]
    if token.common_noun_cat is not None:
        requirement = f"common-noun category {token.common_noun_cat!r}"
        broader_domain = "root sense 'noun'"
        fillers = _lexical_fillers(reg, sense="noun")
    elif token.cat is not None:
        root = reg.root_sense(token.cat)
        requirement = f"category {token.cat!r}"
        broader_domain = f"root sense {root!r}"
        if token.attributive_counted:
            fillers = _attributive_counted_fillers(reg)
        elif token.counted and token.qualified:
            fillers = _counted_qualified_fillers(reg)
        elif token.counted:
            fillers = _counted_fillers(reg)
        elif token.possessed:
            fillers = _possessed_fillers(reg, fixtures, requested_number=token.number or token.generation_number)
        elif token.qualified:
            fillers = _qualified_fillers(reg)
        elif root == "noun" and token.number == "plural":
            fillers = [
                _Filler(
                    surface=surface,
                    identity=singular,
                    number="plural",
                )
                for surface, singular in sorted(
                    reg.plural_to_singular.items()
                )
                if _is_atomic_noun_surface(surface, reg)
            ]
        else:
            fillers = _lexical_fillers(
                reg,
                sense=root,
                bare_form=token.bare_form,
                finite_form=token.finite_form,
                present_participle=token.present_participle,
                past_participle=token.past_participle,
            )
    elif token.type == "nonstate_verb":
        requirement = "type 'nonstate_verb'"
        broader_domain = "type 'verb'"
        fillers = _lexical_fillers(reg, sense="verb")
    elif token.type == "future_modal":
        requirement = "type 'future_modal'"
        broader_domain = "type 'modal'"
        fillers = _lexical_fillers(reg, sense="modal")
    else:
        result = None
        with _CACHE_LOCK:
            _BOUNDARY_DOMAIN_CACHE[key] = result
            _BOUNDARY_DOMAIN_CACHE.move_to_end(key)
            while len(_BOUNDARY_DOMAIN_CACHE) > _MAX_DOMAIN_CACHE_ENTRIES:
                _BOUNDARY_DOMAIN_CACHE.popitem(last=False)
        return result

    strict = set(_domain(token, reg, fixtures))
    outside = [
        filler
        for filler in _qualify_domain(
            token,
            fillers,
            reg,
            enforce_common_noun_cat=False,
        )
        if filler not in strict
    ]
    result = (
        (outside, requirement, broader_domain)
        if outside
        else None
    )
    with _CACHE_LOCK:
        _BOUNDARY_DOMAIN_CACHE[key] = result
        _BOUNDARY_DOMAIN_CACHE.move_to_end(key)
        while len(_BOUNDARY_DOMAIN_CACHE) > _MAX_DOMAIN_CACHE_ENTRIES:
            _BOUNDARY_DOMAIN_CACHE.popitem(last=False)
    return result


