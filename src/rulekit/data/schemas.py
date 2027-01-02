"""Pydantic models for every rulekit YAML document kind.

Each document declares `format: rulekit/<kind>@<version>`; the loader picks
the model from KIND_MODELS. These models are the single source of truth for
the file formats — the registry compiles from them and the web editor's
JSON Schema is exported from them.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from datetime import date
from typing import Annotated, Literal
import math
import re

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, ValidationInfo, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------------
# lexicon
# ---------------------------------------------------------------------------


class VerbInfo(StrictModel):
    """Verb inflection metadata mapping a surface form to its canonical lemma and finiteness."""

    lemma: str | None = Field(default=None, description="Canonical base verb lemma for this inflected surface (e.g., past or 3rd-person form).")
    past_participle: bool = Field(default=False, description="Marks an explicit irregular or declared past participle surface.")
    number: Literal["singular", "plural"] | None = Field(default=None, description="Grammatical subject number required by this verb surface, when different from noun number.")
    finite: bool | None = Field(default=None, description="Whether this form can act as a finite verb (set false on non-finite participles so they do not inherit finite verb categories).")


class AnaphoricForm(StrictModel):
    """Pack-owned form family; referent number is not verb agreement number."""

    paradigm: str = Field(min_length=1, description="Anaphoric family identifier grouping compatible pronoun forms.")
    referent_numbers: list[Literal["singular", "plural"]] = Field(min_length=1, description="Grammatical numbers of antecedents this anaphoric form can refer to.")

    @model_validator(mode="after")
    def _unique_numbers(self) -> "AnaphoricForm":
        if self.paradigm != self.paradigm.strip():
            raise ValueError("anaphoric paradigm must be trimmed")
        if len(self.referent_numbers) != len(set(self.referent_numbers)):
            raise ValueError("anaphoric referent numbers must be unique")
        return self


class SubSenseDef(StrictModel):
    """Named lexical sub-sense distinguishing same-POS homonyms (e.g. currency vs. mass)."""

    base_sense: Literal["noun", "verb", "adjective", "adverb"] = Field(default="noun", description="Underlying part-of-speech sense declared in the entry's senses list.")
    countability: Literal["count", "mass"] | None = Field(default=None, description="Countability of this sub-sense; mass-only sub-senses do not propagate onto distinct plural forms.")
    number: Literal["singular", "plural"] | None = Field(default=None, description="Grammatical number restriction specific to this sub-sense.")
    notes: str | None = Field(default=None, description="Author notes clarifying the domain and boundaries of this sub-sense.")


class LexiconEntry(StrictModel):
    """Lexical declaration for one word or multiword phrase."""

    senses: list[str] = Field(description="Part-of-speech senses carried by this surface (e.g., noun, verb, adjective, adverb, preposition, pronoun).")
    plural: str | list[str] | None = Field(default=None, description="Declared plural noun surface(s) inheriting noun categories from this singular lemma.")
    number: Literal["singular", "plural"] | None = Field(default=None, description="Inherent grammatical number of this lexical surface.")
    anaphoric_form: AnaphoricForm | None = Field(default=None, description="Anaphoric paradigm metadata for pronoun entries.")
    verb: VerbInfo | None = Field(default=None, description="Verb morphology metadata linking inflected forms to their canonical lemma and finiteness.")
    sub_senses: dict[str, SubSenseDef] = Field(default_factory=dict, description="Named same-POS homonym sub-senses (referenced in categories as word#sub_sense).")
    # An explicitly indivisible multiword expression. Unlike an ordinary
    # compositional compound, this phrase owns its full lexical identity.
    lexical_phrase: bool = Field(default=False, description="Marks an indivisible multiword expression that owns its full lexical identity rather than condensing compositionally.")
    notes: str | None = Field(default=None, description="Optional author notes explaining lexical classification or disambiguation boundaries.")

    def plurals(self) -> list[str]:
        if self.plural is None:
            return []
        return [self.plural] if isinstance(self.plural, str) else list(self.plural)

    def number_for_sense(self, sense: str) -> str | None:
        """A noun/verb homograph can have different agreement in each use."""
        if sense == 'verb' and self.verb is not None and self.verb.number is not None:
            return self.verb.number
        return self.number

    @model_validator(mode="after")
    def _sense_scoped(self) -> "LexiconEntry":
        if self.verb is not None and "verb" not in self.senses:
            raise ValueError("verb info on an entry without a verb sense")
        if self.anaphoric_form is not None and "pronoun" not in self.senses:
            raise ValueError("anaphoric form on an entry without a pronoun sense")
        if self.plural is not None and "noun" not in self.senses:
            raise ValueError("plural on an entry without a noun sense")
        if (self.lexical_phrase and self.senses not in (["noun"], ["adverb"], ["adjective"])
                and not (self.senses == ["verb"] and self.verb and self.verb.lemma)):
            raise ValueError("lexical phrases require one noun, adjective or adverb sense, or a verb with a declared lemma")
        for sub_name, sub_def in self.sub_senses.items():
            if not sub_name.isidentifier() or sub_name != sub_name.lower():
                raise ValueError(
                    f"sub-sense name {sub_name!r} must be a lowercase identifier"
                )
            if sub_def.base_sense not in self.senses:
                raise ValueError(
                    f"sub-sense {sub_name!r} references undeclared base sense {sub_def.base_sense!r}"
                )
        return self


class LexiconDoc(StrictModel):
    """Pack lexicon document declaring words, senses, morphology, and sub-senses."""

    format: Literal["rulekit/lexicon@1"] = Field(description="Document format discriminator for pack lexicon files.")
    entries: dict[str, LexiconEntry] = Field(description="Map of lowercase lexicon surfaces to their lexical definitions.")


# ---------------------------------------------------------------------------
# categories (hierarchy + antonyms + context synonyms + attrs)
# ---------------------------------------------------------------------------


DimensionSpec = str | dict[str, int]


class DerivedAttributeDef(StrictModel):
    """A typed arithmetic property; names bind to roles, never text positions."""

    inputs: dict[str, DimensionSpec]
    expr: str = Field(min_length=1)
    result_dimension: DimensionSpec
    constants: dict[str, float] | list[str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _well_formed(self) -> "DerivedAttributeDef":
        for name in (*self.inputs, *self.constants):
            if not name.isidentifier():
                raise ValueError("formula parameter and constant names must be identifiers")
        if self.inputs.keys() & set(self.constants):
            raise ValueError("formula inputs and constants must be distinct")
        if isinstance(self.constants, dict) and any(not math.isfinite(v) for v in self.constants.values()):
            raise ValueError("formula constants must be finite")
        for dimension in (*self.inputs.values(), self.result_dimension):
            names = (dimension,) if isinstance(dimension, str) else dimension
            if any(not name.isidentifier() for name in names):
                raise ValueError("dimension names must be identifiers")
        return self


class CategoryDef(StrictModel):
    """Taxonomy, behavioral flags, and lexical frame contracts for one category."""

    parent: str = Field(description="Immediate parent category in the single-root sense hierarchy (terminates at a root sense like noun, verb, adjective, preposition).")
    attrs: dict[str, float] = Field(default_factory=dict, description="Fixed numeric properties attached to members of this category (e.g., side count, projection axis).")
    formulas: dict[str, DerivedAttributeDef] = Field(default_factory=dict, description="Typed arithmetic formulas deriving properties from category member measurements.")
    # Explicit parameter equalities, e.g. both rectangle sides bind to a
    # square's side. Membership alone never supplies these relationships.
    parameter_bindings: dict[str, str] = Field(default_factory=dict, description="Explicit formula parameter equalities inherited by members (e.g., mapping width to side).")
    # Nominal role sets may include other nominal families (and descendants)
    # without inheriting their taxonomy or behavioral flags. No word copying.
    includes: list[str] = Field(default_factory=list, description="Other categories whose members are unioned into this category without inheriting their taxonomy or behavioral flags.")
    # Explicitly separate nominal families. Non-membership is otherwise
    # unknown; sibling categories and incomplete word lists are not negation.
    disjoint_with: list[str] = Field(default_factory=list, description="Categories guaranteed to share no member (or same word#sub_sense) with this category; enforced at compile and lint time.")
    antonym: str | None = Field(default=None, description="Symmetric opposite category for antonymous pairs (members must be disjoint and opposite in polarity).")
    # Direction for polarity-pair categories (lose=-1/acquire=+1, fewer=-1/
    # more=+1). Consumed by sign(<slot>) in rule emit expressions — the
    # polarity is DATA, derived nowhere else (the difg LOSS_VERBS lesson).
    polarity: Literal[1, -1] | None = Field(default=None, description="Signed direction (+1 or -1) consumed by sign(<slot>) expressions and polarity_compatible checks.")
    interchangeable: bool = Field(default=False, description="Members denominate the same underlying quantity (e.g., currency), allowing a factless ask to resolve to the unique in-store member.")
    superordinate: bool = Field(default=False, description="Author-vetted exhaustive closed subtype family whose name can sum its members' quantities across sentences.")
    coordinated_superordinate: bool = Field(default=False, description="Open-ended superclass that may total member subtypes only when emitted by a single explicit coordinated premise.")
    dimension: bool = Field(default=False, description="Unit/dimension family (e.g., length, mass) opt-in for dimension-aggregate asks via _resolve_dimension_measure.")
    selectional_roles: dict[str, str] = Field(default_factory=dict, description="Semantic role -> required noun category contract for verb categories (e.g., actor, theme, recipient), inherited down the taxonomy.")
    explicit_frame_only: bool = Field(default=False, description="When true, this category's selectional_roles apply only when a rule explicitly names this family in frame_categories.")
    selectional_role_numbers: dict[
        str, Literal["singular", "plural"]
    ] = Field(default_factory=dict, description="Optional grammatical-number requirement per semantic role in selectional_roles.")
    surface_only: bool = Field(default=False, description="When true, verb category membership stays strictly on explicitly listed surface forms instead of inheriting across finite/bare inflections.")
    authoring_tier: Literal["entry", "internal"] | None = Field(default=None, description="Optional authoring palette classification: 'entry' for public semantic families recommended when placing new words, or 'internal' for narrow grammatical plumbing.")
    notes: str | None = Field(default=None, description="Author notes documenting semantic scope, boundaries, and rationale for this category.")

    @model_validator(mode="after")
    def _one_superordinate_contract(self) -> "CategoryDef":
        if self.attrs.keys() & self.formulas.keys():
            raise ValueError("a property cannot be both scalar and derived")
        if any(not math.isfinite(value) for value in self.attrs.values()):
            raise ValueError("category attributes must be finite")
        if any(not name.isidentifier() for pair in self.parameter_bindings.items() for name in pair):
            raise ValueError("parameter bindings must name identifiers")
        if self.superordinate and self.coordinated_superordinate:
            raise ValueError(
                "a category cannot be both closed and coordinated-only "
                "superordinate"
            )
        return self

    @model_validator(mode="after")
    def _selectional_role_names(self) -> "CategoryDef":
        for role, category in self.selectional_roles.items():
            if not role or role.strip() != role:
                raise ValueError(
                    "selectional role names must be non-empty and trimmed"
                )
            if not category or category.strip() != category:
                raise ValueError(
                    "selectional role categories must be non-empty and trimmed"
                )
        for role in self.selectional_role_numbers:
            if not role or role.strip() != role:
                raise ValueError(
                    "selectional role number names must be non-empty and trimmed"
                )
        return self


class ContextSynonym(StrictModel):
    gate: str  # governing category that must be present in the text
    forms: list[str]


class SubjectRoleDerivation(StrictModel):
    """A verb-licensed role for its grammatical subject.

    Every listed preposition is both a licence and a preservation policy:
    ``teach`` plus ``at`` may derive ``teacher at PLACE``. An unlisted PP is
    not silently dropped and does not derive an unscoped role.
    """

    role: str
    preserve_prepositions: list[str]

    @model_validator(mode="after")
    def _complete_unique_policy(self) -> "SubjectRoleDerivation":
        if not self.role:
            raise ValueError("a subject-role derivation needs a role")
        if not self.preserve_prepositions:
            raise ValueError(
                "a subject-role derivation needs at least one preserved "
                "preposition"
            )
        if len(self.preserve_prepositions) != len(
            set(self.preserve_prepositions)
        ):
            raise ValueError(
                "a subject-role derivation repeats a preserved preposition"
            )
        return self


class AdpositionRoleDef(StrictModel):
    """One declarative preposition semantic licence (verb-hosted or nominal-hosted)."""

    preposition_category: str = Field(description="Preposition category licensing this PP relation.")
    object_category: str | None = Field(default=None, description="Required category of the PP object (required for verb-hosted frames; optional for nominal-hosted frames).")
    verb_category: str | None = Field(default=None, description="Governing verb category for a verb-hosted PP frame (mutually exclusive with host_category).")
    host_category: str | None = Field(default=None, description="Governing noun category for a nominal-hosted PP frame (mutually exclusive with verb_category).")
    allow_name_object: bool = Field(default=False, description="Allow proper names to fill the PP object slot in a verb-hosted frame.")

    @model_validator(mode="after")
    def _valid_host_shape(self) -> "AdpositionRoleDef":
        if self.verb_category is not None and self.host_category is not None:
            raise ValueError(
                "adposition role frame cannot declare both verb_category and host_category"
            )
        if self.verb_category is not None:
            if not self.object_category:
                raise ValueError(
                    "verb-hosted adposition role frame requires object_category"
                )
        elif self.host_category is not None:
            if self.allow_name_object:
                raise ValueError(
                    "nominal-hosted adposition role frame does not support allow_name_object"
                )
        else:
            raise ValueError(
                "adposition role frame requires either verb_category or host_category"
            )
        return self


class FormulaUnitDef(StrictModel):
    """Canonical unit and the lexical family through which it may convert."""

    unit: str
    category: str


class ElapsedTimeGrammar(StrictModel):
    """Surface frames around a counted or indefinite interval."""

    prefixes: list[str]
    suffixes: list[str]
    vague_quantifiers: list[str]
    approximators: list[str]
    upper_bounds: list[str]
    sequence: list[str]

    def forms(self):
        for marker in self.sequence:
            yield (marker, "none", ""), "unspecified"
        for prefix in self.upper_bounds:
            yield (prefix, "counted", ""), "upper-bound"
        frames = [(prefix, "") for prefix in self.prefixes] + [("", suffix) for suffix in self.suffixes]
        for prefix, suffix in frames:
            yield (prefix, "counted", suffix), "exact"
            for qualifier in self.vague_quantifiers:
                yield (f"{prefix} {qualifier}".strip(), "plural", suffix), "approximate"
            for qualifier in self.approximators:
                yield (f"{prefix} {qualifier}".strip(), "counted", suffix), "approximate"


class ExpenditureClass(StrictModel, frozen=True):
    """One conventional spending heading for a product class and optional modifier gate."""

    purpose: str = Field(min_length=1)
    item: str = Field(min_length=1)
    qualifier: str | None = Field(default=None, min_length=1, description="Required meaning-bearing modifier category.")
    preserving_qualifier: str | None = Field(default=None, min_length=1, description="Optional modifier category preserving the bare classification.")
    basis: Literal["purchase", "payment"] | None = None
    effect: Literal["include", "exclude"] = Field(default="include", description="Explicit exclusion applies only to this spending heading.")

    @model_validator(mode="after")
    def _modifier_contract(self):
        if self.qualifier and self.preserving_qualifier:
            raise ValueError("a modifier cannot be both required and optional")
        return self


class GrammaticalRole(StrictModel):
    """Closed function words shared by ordinary and calculation productions."""

    kind: Literal["article", "determiner", "rate", "expletive", "existential", "binder",
                  "anaphor", "operator", "connector", "contraction"]
    categories: list[str] = Field(default_factory=list, description="Ordered closed categories contributing exact forms.")
    forms: list[str] = Field(default_factory=list, description="Additional lexical grammatical forms.")


class CategoriesDoc(StrictModel):
    """Pack categories document declaring taxonomy, members, and compatibility tables."""

    format: Literal["rulekit/categories@1"] = Field(description="Document format discriminator for pack category files.")
    grammatical_roles: dict[str, GrammaticalRole] = Field(default_factory=dict, description="Closed grammatical positions and their licensed forms.")
    categories: dict[str, CategoryDef] = Field(default_factory=dict, description="Category declarations defining parent taxonomy, flags, includes, disjoint_with, and selectional_roles.")
    members: dict[str, list[str]] = Field(default_factory=dict, description="Category -> list of lexicon words (or word#sub_sense keys) belonging directly to that category.")
    attribute_compatibility: dict[str, list[str]] = Field(default_factory=dict, description="Descriptor category -> noun categories it may modify or govern (adjectives, comparatives, prepositions, nominal modifiers).")
    adverb_verb_compatibility: dict[str, list[str]] = Field(default_factory=dict, description="Adverb category -> verb categories whose temporal or aspectual form it may modify.")
    measure_holder_compatibility: dict[str, list[str]] = Field(default_factory=dict, description="Measure category -> noun categories whose members can bear that measured dimension.")
    partitive_measure_compatibility: dict[str, list[str]] = Field(default_factory=dict, description="Measure/container category -> noun categories licensed as the complement in 'MEASURE of SUBSTANCE'.")
    expenditure_classes: list[ExpenditureClass] = Field(default_factory=list, description="Conventional spending headings for item categories, optionally requiring a qualifier category. Multiple distinct headings leave membership unresolved.")
    subject_role_derivations: dict[str, SubjectRoleDerivation] = Field(default_factory=dict, description="Verb lemma -> derived subject role and the PP prepositions preserved on that role.")
    adposition_roles: dict[
        str, AdpositionRoleDef | list[AdpositionRoleDef]
    ] = Field(default_factory=dict, description="Semantic PP role -> category-gated verb-hosted or nominal-hosted preposition attachment frames.")
    temporal_offsets: dict[str, float] = Field(default_factory=dict, description="Time-sensed deictic marker -> signed numeric offset from the document's present moment.")
    elapsed_time: ElapsedTimeGrammar | None = Field(default=None, description="Surface frame markers around counted or indefinite elapsed-time intervals.")
    context_synonyms: dict[str, ContextSynonym] = Field(default_factory=dict, description="Concept key -> governing category gate and synonymous surface forms.")
    attrs: dict[str, dict[str, float]] = Field(default_factory=dict, description="Per-word scalar numeric properties (e.g., side counts, factor values).")
    formulas: dict[str, dict[str, DerivedAttributeDef]] = Field(default_factory=dict, description="Per-word typed arithmetic formulas deriving secondary attributes.")
    parameter_bindings: dict[str, dict[str, str]] = Field(default_factory=dict, description="Per-word formula parameter equality bindings.")
    formula_units: dict[str, str | FormulaUnitDef] = Field(default_factory=dict, description="Canonical base units for physical dimensions used in derived formulas.")
    formula_constants: dict[str, float] = Field(default_factory=dict, description="Named numeric constants available inside derived property formulas.")
    property_aliases: dict[str, str] = Field(default_factory=dict, description="Surface property alias -> canonical property name.")
    part_counts: dict[str, str] = Field(default_factory=dict, description="Part noun -> property name giving the count of those parts on a whole.")

    @model_validator(mode="after")
    def _compatibility_targets(self) -> "CategoriesDoc":
        for family, compatibility in (
            ("attribute", self.attribute_compatibility),
            ("adverb-verb", self.adverb_verb_compatibility),
            ("measure-holder", self.measure_holder_compatibility),
            ("partitive-measure", self.partitive_measure_compatibility),
        ):
            for source, targets in compatibility.items():
                if not targets:
                    raise ValueError(
                        f"{family} compatibility {source!r} needs a noun category"
                    )
                if len(targets) != len(set(targets)):
                    raise ValueError(
                        f"{family} compatibility {source!r} repeats a noun category"
                    )
        return self

    @model_validator(mode="after")
    def _complete_unique_adposition_frames(self) -> "CategoriesDoc":
        for role, declared in self.adposition_roles.items():
            frames = declared if isinstance(declared, list) else [declared]
            if not frames:
                raise ValueError(f"adposition role {role!r} needs a frame")
            has_verb = any(frame.verb_category is not None for frame in frames)
            has_host = any(frame.host_category is not None for frame in frames)
            if has_verb and has_host:
                raise ValueError(
                    f"adposition role {role!r} cannot mix verb-hosted and nominal-hosted frames"
                )
            signatures = [
                (
                    frame.preposition_category,
                    frame.object_category,
                    frame.verb_category,
                    frame.host_category,
                    frame.allow_name_object,
                )
                for frame in frames
            ]
            if len(signatures) != len(set(signatures)):
                raise ValueError(
                    f"adposition role {role!r} repeats an identical frame"
                )
        return self


# ---------------------------------------------------------------------------
# numbers (number words, scales, multipliers, fractions, operators)
# ---------------------------------------------------------------------------


class NumbersDoc(StrictModel):
    """Number words, scales, multipliers, fractions, operators, currencies, and percents."""

    format: Literal["rulekit/numbers@1"] = Field(description="Document format discriminator for pack numbers files.")
    numbers: dict[str, float] = Field(default_factory=dict, description="Cardinal/ordinal number words mapped to numeric values (e.g., seven -> 7).")
    scales: dict[str, float] = Field(default_factory=dict, description="Multiplicative scale words (e.g., dozen -> 12, hundred -> 100).")
    multipliers: dict[str, float] = Field(default_factory=dict, description="Multiplicative frequency/ratio adverbs (e.g., twice -> 2).")
    fractions: dict[str, float | Annotated[str, Field(pattern=r"^[0-9]+/[1-9][0-9]*$")]] = Field(
        default_factory=dict,
        description="Fraction words mapped to exact ratios or floats (e.g., half -> 1/2).",
    )
    # Count-requiring plural surface -> singular fraction lemma.
    fraction_plurals: dict[str, str] = Field(default_factory=dict, description="Plural fraction surfaces mapped to their singular fraction lemma (e.g., thirds -> third).")
    operators: dict[str, str] = Field(default_factory=dict, description="Arithmetic operator words mapped to operator symbols (e.g., plus -> '+').")
    currencies: dict[str, str] = Field(default_factory=dict, description="Currency symbols mapped to canonical currency lemmas (e.g., '$' -> dollar).")
    percents: dict[str, float] = Field(default_factory=dict, description="Percent tokens mapped to their scaling factor (e.g., percent -> 0.01).")


# ---------------------------------------------------------------------------
# obligations (role -> needs)
# ---------------------------------------------------------------------------


class RoleObligation(StrictModel):
    """Grammatical obligations attached to a lexical sense or word role."""

    needs: list[str] = Field(description="Obligation labels that must be discharged for this role (e.g., subject, object, refers).")
    optional: list[str] = Field(default_factory=list, description="Subset of needs that may remain unsatisfied without triggering an unmet-obligation decline.")
    direction: dict[str, Literal["left", "right", "either"]] = Field(default_factory=dict, description="Expected linear direction from the role to its satisfier (left, right, or either).")
    notes: str | None = Field(default=None, description="Human-readable rationale for this obligation declaration.")

    @model_validator(mode="after")
    def _optional_subset(self) -> "RoleObligation":
        extra = set(self.optional) - set(self.needs)
        if extra:
            raise ValueError(f"optional needs not declared in needs: {sorted(extra)}")
        return self


class ObligationsDoc(StrictModel):
    """Pack obligations document mapping lexical roles to structural needs."""

    format: Literal["rulekit/obligations@1"] = Field(description="Document format discriminator for pack obligations files.")
    roles: dict[str, RoleObligation] = Field(description="Role/sense name -> grammatical obligations attached to units carrying that role.")


# ---------------------------------------------------------------------------
# pattern rules + asks
# ---------------------------------------------------------------------------

SLOT_TYPES = (
    "number", "ordinal", "scale_label", "fraction", "multiplier", "nonunit_multiplier", "ratio",
    "name", "noun", "plural", "counted",
    "entity", "verb", "auxiliary", "modal", "future_modal",
    "pronoun", "word",
    "adjective", "possessed", "qualified", "percent",
    # an EVENT verb: verb-sensed and NOT in the `state` category — the
    # verbal logic rules gate on this so 'is'/'was' sentences stay the
    # copular rules' territory (the v1 'be'-twin lesson)
    "nonstate_verb",
    # a NAME-SENSED unit ONLY — unlike `name`, a resolved pronoun never
    # satisfies it. The bare-plural universal rule reads "Mushrooms are
    # fungi" as a GENERIC (∀), and a pronoun subject is definite reference
    # ("They are dogs" states a fact about the antecedents) — admitting it
    # would mint a universal from a ground statement.
    "proper_name",
    # a PREPOSITION-sensed unit — the composition rules capture the PP's
    # preposition as its own slot (VerbalRelation.prep) so the relation's
    # segmentation is match-token work, never key surgery
    "preposition",
    # a plural common noun that can head a GENERIC: sense noun, number
    # plural, no `owner` (a possessive subject is definite reference), no
    # `qualifier` (compound generics stay unread — monotone-safe), and NO
    # count value — merge-count folds "Three dogs" into one plural NOUN
    # unit, and "Three dogs are pets" is about three particular dogs, not
    # dogkind (caught by an adversarial probe, not the first test round).
    "bare_plural",
    # A bare-plural GENERIC that may carry a compound modifier. Like
    # `bare_plural`, this refuses possessive and counted units; unlike it, the
    # complete qualified class phrase remains available to the emitter. This
    # is the structural shape of "all head teachers", not a license for any
    # particular modifier.
    "generic_plural",
    # a COORDINATE TUPLE ("(3,4)", "(1,2)") — numbers.py's _TUPLE gives it
    # value_kind "tuple" and a `components` feature; senses.py gives it the
    # `tuple` sense. Structurally disjoint from every other slot type: no
    # scalar-valued unit is ever a tuple and vice versa, so a `point` slot can
    # never tie-break collide with a `number` slot.
    "point",
    # an ISO DATE ("2024-01-01") — numbers.py's _ISO_DATE gives it value_kind
    # "date" and a `components` feature; senses.py gives it the `date` sense.
    # Disjoint from every scalar slot type on the same argument as `point`: a
    # date carries no scalar, so it can never collide with a `number` slot.
    "date",
    # a CHEMICAL FORMULA ("H2O", "NaCl") — numbers.py's `_FORMULA`, gated on
    # every symbol being a key in the element table so an acronym-shaped word
    # cannot masquerade as a compound.
    "formula",
    # mining candidate conjunct-comparative-quantities: a BARE common-noun
    # holder ("the vehicle", "the animal") — sense noun, no `owner` feature
    # (never a possessive-merged noun, see `possessed`), no `qualifier`
    # feature (never an attribute-merged noun, see `qualified`), singular
    # only. Structurally DISJOINT from both `possessed` and `qualified` (no
    # unit can carry BOTH a bare identity and either merge tag), and from
    # `name` (a name's sense is never `noun`) — so a new ask built on this
    # type can never tie-break collide with ask/how-many-entity-possessed or
    # ask/how-many-entity-qualified the way widening `who` to `type: entity`
    # on ask/how-many-entity itself already tried and reverted (see that
    # ask's own comment). Singular-only so it cannot steal a plural
    # common-noun subject from the plural-combined ask family.
    "common_noun",
)


class GenerationPart(StrictModel):
    """One lexical position in a bounded, generation-only phrase."""

    cat: str | None = None
    forms: list[str] | None = Field(default=None, min_length=1)
    names: str | None = Field(default=None, min_length=1)
    number: Literal["singular", "plural"] | None = None
    optional: bool = False

    @model_validator(mode="after")
    def _source(self):
        if self.number and not self.cat:
            raise ValueError("phrase number requires a noun category")
        if self.names and (self.cat or self.forms):
            raise ValueError("a name group supplies its own phrase domain")
        if not (self.cat or self.forms or self.names):
            raise ValueError("a phrase part requires a lexical source")
        if self.forms and any(len(w.split()) != 1 or w.strip() != w for w in self.forms):
            raise ValueError("phrase forms must be individual words")
        return self


class GenerationPhrase(StrictModel):
    """A product of lexical domains. Its boundaries never restrict reading."""

    parts: list[GenerationPart] = Field(min_length=1)
    indefinite: bool = False
    list_sizes: list[int] | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _content(self):
        if self.list_sizes and (min(self.list_sizes) < 2 or len(set(self.list_sizes)) != len(self.list_sizes)):
            raise ValueError("list_sizes must specify distinct sizes of at least two")
        if all(p.optional for p in self.parts):
            raise ValueError("a generated phrase needs required content")
        return self


class GenerationEnumeration(StrictModel):
    """Bounded member domains, verified by the reader's list grammar."""

    size: int = Field(default=2, ge=2, le=5)
    members: list[str] = Field(default_factory=list, max_length=8)
    names: str | None = None
    shared_unit: str | None = None
    count_slot: str | None = None

    @model_validator(mode="after")
    def _members(self):
        if bool(self.names) == bool(self.members):
            raise ValueError("choose member forms or a group of names")
        if any(not m.strip() for m in self.members) or len(set(self.members)) != len(self.members):
            raise ValueError("enumeration member choices must be distinct and nonempty")
        if not self.shared_unit and self.members and self.size > len(self.members):
            raise ValueError("not enough distinct members")
        return self


class MatchToken(StrictModel):
    """One position in a match sequence: a literal or a typed/gated slot."""

    # A literal fold, or an ALTERNATION over folds ("one of these words").
    #
    # The alternation exists because a CATEGORY cannot always express the
    # choice: a category roots at exactly ONE sense (registry: a member lacking
    # the root sense is a CompileError), so words carrying an off-class sense
    # can never join one -- 'any' is article-sensed, 'many' is interrogative
    # (not a root sense at all), 'second'/'average' are the documented lexicon
    # traps. `packs/arithmetic/rules/core.yaml` names the gap outright: "there
    # is no OR primitive over match tokens".
    #
    # PREFER A CATEGORY WHEN ONE FITS. A category NAME is addressable by
    # `span_blocks` from other rules and is visible to the blast-radius lint;
    # an alternation is deliberately neither -- it is grammatical skeleton,
    # scoped to the rule that writes it. A closed grammatical alternation
    # can pin an exact surface-only category and bind its overt form.
    # Lint rejects drift from that category or an operator spelling pair.
    #
    # It contributes ZERO gate depth (see patterns._ask_rank) BY DESIGN: an
    # alternation must rank exactly as the N separate rules it replaces, or a
    # collapse stops being a provable no-op.
    syntax: list[str] | None = Field(default=None, min_length=1, description="Complete alternatives for a bounded typed span. Shared fragments and operand types are resolved at pack compilation.")
    lit: str | list[str] | None = Field(default=None, description="Grammatical literal word (or alternation list) matched directly on folded surface text.")
    role: str | None = Field(default=None, min_length=1, description="Closed grammatical role. An explicit lit may restrict its alternatives.")
    operator_spelling: str | None = Field(default=None, min_length=1, description="Full spelling paired with the abbreviated op in this ask's resolves.")
    slot: str | None = Field(default=None, description="Binding name for this matched unit, referenced in where predicates, consumes, emits, and resolves.")
    type: str | None = Field(default=None, description="Built-in structural slot type (e.g., entity, name, noun, plural, counted, number, fraction, verb, pronoun).")
    cat: str | None = Field(default=None, description="Pack-declared category gate that the matched unit's lemma/surface (and active sub-sense) must belong to.")
    nominal_categories: list[str] = Field(default_factory=list, description="Additional overt forms licensed as subjects, such as group labels and pending group pronouns.")
    common_noun_cat: str | None = Field(default=None, description="Semantic category gate applied only when an entity slot binds a common noun (proper names and pronouns remain open).")
    context_role: Literal["matrix_subject", "matrix_predicate", "antecedent"] | None = Field(default=None, description="Borrow a host clause's subject, predicate, or adjacent antecedent without consuming its words.")
    lookahead: bool = Field(default=False, description="Test a right-boundary token at the end of a rule without consuming or claiming that unit.")
    count_noun: bool = Field(default=False, description="Require a noun with a declared count paradigm, including when the surface itself is singular.")
    counted: bool = Field(default=False, description="Require a category-gated noun to be a condensed counted unit (e.g., '4 years', not bare 'years').")
    singleton_event_of: str | None = Field(default=None, description="A counted item may use the single object of this predicate slot for the event only.")
    unpossessed: bool = Field(default=False, description="Exclude a possessive owner without removing labels or descriptive qualifiers.")
    possessed: bool = Field(default=False, description="Require a category-gated noun to carry a possessive owner (e.g., 'Aven's age').")
    qualified: bool = Field(default=False, description="Require a category-gated noun to carry a retained attribute or compound modifier (e.g., 'science courses').")
    allow_head_count: bool = Field(default=False, description="Also admit an outer count on a sized noun. Emit the modifier size and head count separately.")
    attributive_counted: bool = Field(default=False, description="Require a qualified noun with a hyphenated numeric modifier (e.g., 'a 100-page book') licensed by measure_holder_compatibility.")
    qualifier_cat: str | None = Field(default=None, description="Category gate applied to the retained modifier of a qualified noun while cat gates its head.")
    all_qualifiers: bool = Field(default=False, description="Require every retained modifier, including nested qualifiers, to belong to qualifier_cat.")
    number: Literal["singular", "plural"] | None = Field(default=None, description="Require explicit singular or plural grammatical number on the matched unit.")
    standalone: bool = Field(default=False, description="Require a number slot to bind a standalone scalar rather than a condensed counted noun.")
    integer: bool = Field(default=False, description="Require a whole integer value on a number or counted noun slot.")
    word_form: bool = Field(default=False, description="Require a scalar number written as a declared number word rather than digits (e.g., 'one', not '1').")
    value_positive: bool = Field(default=False, description="Require a finite numeric value strictly greater than zero.")
    value_min: float | None = Field(default=None, description="Inclusive minimum numeric value accepted by this number or counted slot.")
    value_max: float | None = Field(default=None, description="Inclusive maximum numeric value accepted by this number or counted slot.")
    fraction_within_whole: bool = Field(default=False, description="Bound a fraction or percentage representing a part of a finite whole to [0, 1].")
    fraction_proper: bool = Field(default=False, description="Require a strictly proper subset share (0 < value < 1), excluding 0 and whole fractions like 'ten tenths'.")
    allow_percent_endpoints: bool = Field(default=False, description="With fraction_proper, still permit explicit 0% and 100% percentage surfaces.")
    generation_proper_fraction: bool = Field(default=False, description="Generation-only: prefer strictly proper word fractions (0 < v < 1) even when endpoints are accepted.")
    generation_positive_count: bool = Field(default=False, description="Generate a positive count while retaining valid zero readings.")
    generation_positive_fraction: bool = Field(default=False, description="Generation-only: choose a positive fraction, including ratios above one when licensed.")
    word_fraction_within_whole: bool = Field(default=False, description="Bound word/slash fractions to [0, 1] while exempting percentage surfaces (e.g., '150% more').")
    fraction_positive: bool = Field(default=False, description="Require a strictly positive fraction magnitude (> 0).")
    generation_explicit_unit_fraction: bool = Field(default=False, description="Generation-only: spell out the numerator on unit fractions (e.g., 'one third' rather than bare 'third').")
    explicit_unit_fraction: bool = Field(default=False, description="Require single-word unit fractions outside bare_pre_determiner_fraction to carry an explicit numerator or article ('one eighth', 'an eighth').")
    multiplier_cat: str | None = Field(default=None, description="Category gate restricting lexical multipliers on a multiplier or ratio slot (e.g., separating frequency from scale).")
    generation_all_numbers: bool = Field(default=False, description="Generation-only: sample both singular and plural surfaces on a number-neutral noun category slot.")
    generation_number: Literal["singular", "plural"] | None = Field(default=None, description="Generation-only: prefer singular or plural realization on a number-neutral slot.")
    referential: bool = Field(default=False, description="Require a complete noun phrase (name, pronoun, counted/possessed/plural, or determiner-bearing singular) rather than a floating bare singular.")
    generation_referential: bool = Field(default=False, description="Generation-only: prefer realizing a complete referential noun phrase with a determiner.")
    generation_indefinite: bool = Field(default=False, description="Generation-only: introduce a referential singular noun with an indefinite article ('a/an').")
    generation_qualifier_cat: str | None = Field(default=None, description="Generation-only: prefer modifiers from this category when realizing a qualified noun.")
    generation_include: bool = Field(default=False, description="Generation-only: include this reader-optional group when generating standalone examples.")
    generation_omit: bool = Field(default=False, description="Generation-only: omit this reader-optional group unless the author requests it.")
    generation_literal: str | None = Field(default=None, description="Default choice among reader literals. Structural probes can still select any alternative.")
    generation_currency_symbol: bool = Field(default=False, description="Realize a counted currency with its symbol, including monetary offsets.")
    generation_word_count: bool = Field(default=False, description="Spell out the count of a noun using a registered number word.")
    attributive_unit: bool = Field(default=False, description="Allow a counted singular unit in pre-head attributive position regardless of count (e.g., 'a 50-minute extension').")
    article_on_qualifier: bool = Field(default=False, description="Permit an article before a modifier preceding the count (e.g., 'an additional 6 cents').")
    generation_bare_reference: bool = Field(default=False, description="Generation-only: omit an extra determiner on a referential slot when a preceding rule literal already supplies one.")
    determined_plural: bool = Field(default=False, description="Require an identified plural group, rather than a bare class, in a referential slot.")
    open_actor_of: str | None = Field(default=None, min_length=1, description="Predicate governing a supported but unresolved participant in an independent effect, conditional transfer or payer query.")
    resolved_subject: bool = Field(default=False, description="Allow a singular subject reference whose nominal antecedent satisfies this slot.")
    bare_reference_category: str | None = Field(default=None, description="Opt-in exception to referential: nouns in this category may occur bare without a determiner (e.g., 'by day', 'at night').")
    determinerless_category: str | None = Field(default=None, description="Nouns in this category must appear without an article or possessive determiner at this slot (e.g., 'in April').")
    bare: bool = Field(default=False, description="Require a bare noun head with no compound modifier, possessive owner, or instance label.")
    labeled: bool = Field(default=False, description="Require an explicit instance label (e.g., 'Jar A', 'day three') without a descriptive qualifier.")
    class_only: bool = Field(default=False, description="Allow an attribute modifier on a noun but forbid possessive owners and instance labels.")
    uncounted: bool = Field(default=False, description="Require the noun to carry no attached numeric count or measured extent.")
    span: bool = Field(default=False, description="Capture a greedy-longest contiguous run of units as a canonical phrase instead of a single unit.")
    numeric_sequence: Literal["list", "components", "counted_list"] | None = Field(
        default=None, description="A complete, delimited numeric span. Lists and counted lists allow a final coordinating conjunction.",
    )
    enumeration_cat: str | None = Field(default=None, description="Span-only: require every item in a singleton or conjunctive enumeration to belong to this category.")
    enumeration_min_members: int = Field(default=1, ge=1, description="Minimum number of enumerated members required on an enumeration span slot.")
    capture_role: str | None = Field(default=None, description="Bind a single grammatical literal of this lexical role for construction-local obligations.")
    generation_phrase: GenerationPhrase | None = Field(default=None, description="Bounded lexical choices for an open span in generation only.")
    generation_names: str | None = Field(default=None, min_length=1, description="Project fixture group for a named participant in generation.")
    generation_forms: list[str] | None = Field(default=None, min_length=1, description="Narrow a scalar generator domain to these existing forms.")
    generation_enumeration: GenerationEnumeration | None = None
    generation_comma_after: bool = Field(default=False, description="Include a comma after this binding when sampling.")
    generation_name_tail: bool = Field(default=False, description="Complete an owner's literal name with a project spelling fixture.")
    generation_counted_owners: list[str] | None = Field(default=None, min_length=1, description="Counted noun phrases to possess the head during generation.")
    generation_name_pair: bool = Field(default=False, description="Generation-only: realize an enumeration span as two distinct proper names.")
    enumeration_distinct_heads: bool = Field(default=False, description="Require a different nominal head for each list member.")
    enumeration_counted: bool = Field(default=False, description="Require each enumeration member to be a counted nominal retaining its numeric value and reference.")
    enumeration_shared_unit: bool = Field(default=False, description="With enumeration_counted, allow earlier scalars to share the final member's unit (e.g., '6, 8 and 12 years').")
    enumeration_qualified: bool = Field(default=False, description="Allow explicit modifiers on an uncounted category-validated enumeration list.")
    span_blocks: str | list[str] | None = Field(default=None, description="Span-only: category (or list) whose members cannot be swallowed into the captured phrase.")
    at_start: bool = Field(default=False, description="Anchor this first match token so only skippable units may precede it in the sentence.")
    consume_skipped: bool = Field(default=False, description="Allow a literal token to stop the auto-skip loop and explicitly match a skippable unit (e.g., punctuation or articles).")
    blocks_skipped: str | None = Field(default=None, description="Fail the match if a unit in this category was skipped immediately before this token (e.g., indefinite_article).")
    span_head_number: Literal["singular", "plural"] | None = Field(
        default=None, description="Reject conflicting noun number at the head of a nominal span before any prepositional restriction.",
    )
    span_location: Literal["attached", "whole", "exclude_whole"] | None = Field(
        default=None, description="A terminal location modifying a head, a locative predicate alone, or its exclusion.",
    )
    span_requires_noun: bool = Field(
        default=False, description="Require a common noun head with overt agreement and no possessor.",
    )
    span_blocks_values: bool | Literal["operators"] = Field(
        default=False, description="Span-only: exclude all values or unembedded fractions and multipliers."
    )
    span_blocks_counted: bool = Field(default=False, description="Span-only: exclude merged counted or numerically indexed nouns from a logic prose span.")
    temporal_adjunct: bool = Field(default=False, description="Require a closed event-time phrase, including its own determiners.")
    calendar_role: Literal["origin", "coordinate"] | None = Field(default=None, description="Calendar assertion operand with a complete, typed reference.")
    elapsed_time: bool = Field(default=False, description="Require the captured span to match a pack-declared relative elapsed-time interval.")
    plural_class: bool = Field(
        default=False, description="Require plural morphology on an unknown capitalized class.",
    )
    allow_bare_plural: bool = Field(
        default=False, description="Allow known bare-plural class nouns alongside open-vocabulary plural names when plural_class is true.",
    )
    simple_tense: Literal["present", "past", "either"] | None = Field(
        default=None, description="Require a simple finite event verb at the specified perspective, excluding merged perfects.",
    )
    span_blocks_infinitive_after: str | None = Field(
        default=None, description="Block an infinitive after a head in this category.",
    )
    span_blocks_progressive: bool = Field(
        default=False, description="Refuse a leading verbal present participle in a copular complement.",
    )
    singular_finite: bool = Field(default=False, description="A singular subject needs an inflected event verb or an explicitly licensed invariant past.")
    bare_form: bool = Field(default=False, description="Require a verb slot to match its bare base form (fold == lemma).")
    finite_form: bool = Field(default=False, description="Require a finite-capable verb surface, excluding non-finite -ing and non-finite past participles.")
    single_word: bool = Field(default=False, description="Require the slot to bind one original uncondensed token (not a merged particle/compound unit).")
    present_participle: bool = Field(default=False, description="Require an inflected -ing present participle surface differing from its lemma.")
    past_participle: bool = Field(default=False, description="Require an inflected or declared past participle surface.")
    opt: list["MatchToken"] | None = Field(default=None, description="Optional sub-sequence of match tokens that may be omitted as a unit.")

    @property
    def lit_options(self) -> tuple[str, ...]:
        """The folds this token accepts — the ONE definition every caller uses.

        A scalar `lit` is a one-element tuple, so the matcher, the prefilter and
        the overlap linter all take the identical code path whether or not the
        author wrote an alternation.
        """
        if self.lit is None:
            return ()
        return (self.lit,) if isinstance(self.lit, str) else tuple(self.lit)

    @model_validator(mode="after")
    def _one_form(self) -> "MatchToken":
        if self.singleton_event_of is not None and (
                not self.singleton_event_of or self.type != "counted" or self.singleton_event_of == self.slot):
            raise ValueError("singleton_event_of needs a counted item and a separate predicate slot")
        if self.role:
            extras = self.model_dump(exclude_defaults=True).keys() - {
                "role", "lit", "consume_skipped", "at_start", "blocks_skipped", "slot",
                "capture_role", "cat", "generation_literal",
            }
            if extras or (self.capture_role and not self.slot) or (self.slot and not (self.capture_role or self.cat)):
                raise ValueError("a grammatical role needs a closed marker or a typed capture")
            if self.lit is None:
                return self  # revalidate the complete token after resolving the pack role
        if self.syntax is not None and (not self.span or not self.slot or
                self.model_dump(exclude_defaults=True).keys() - {"slot", "span", "syntax"}):
            raise ValueError("syntax requires a plain named span")
        if isinstance(self.lit, list):
            # An alternation of one is a scalar written the long way. Refusing
            # it keeps ONE spelling per meaning, which is what lets a collapse
            # be diffed as a no-op.
            if len(self.lit) < 2:
                raise ValueError(
                    "a `lit` alternation needs at least two options — "
                    "write a plain string for one"
                )
            if any(not isinstance(x, str) or not x for x in self.lit):
                # ⚠ YAML 1.1 coerces a bare `no`/`off`/`yes`/`on` to a BOOLEAN,
                # and inside a list that is far easier to miss than at the
                # scalar `lit: 'no'` the logic pack already quotes. Name it.
                raise ValueError(
                    f"`lit` alternation options must be non-empty strings, got "
                    f"{self.lit!r} — quote YAML booleans like 'no'/'off'/'yes'"
                )
            if len(set(self.lit)) != len(self.lit):
                raise ValueError(f"`lit` alternation has duplicate options: {self.lit!r}")
        if self.generation_counted_owners and not (self.possessed and self.cat):
            raise ValueError("generation_counted_owners requires a possessed category slot")
        if self.generation_name_tail and (not self.span or self.elapsed_time or self.generation_phrase
                                         or self.enumeration_cat or self.generation_name_pair):
            raise ValueError("generation_name_tail requires a plain span")
        if self.generation_phrase and (not self.span or self.elapsed_time or self.generation_name_pair
                                       or self.enumeration_cat):
            raise ValueError("generation_phrase requires a plain span")
        if self.numeric_sequence and (not self.span or not self.slot or
                                      self.model_dump(exclude_defaults=True).keys() - {"slot", "span", "numeric_sequence"}):
            raise ValueError("numeric_sequence requires a plain named span")
        if self.capture_role is not None:
            extra = self.model_dump(exclude_defaults=True).keys() - {
                "lit", "slot", "capture_role", "at_start", "consume_skipped", "role",
            }
            if not isinstance(self.lit, str) or not self.slot or not self.capture_role or extra:
                raise ValueError("capture_role requires a named scalar literal")
            return self
        if self.plural_class and self.type != "proper_name":
            raise ValueError("plural_class requires a proper_name slot")
        if self.allow_bare_plural and not self.plural_class:
            raise ValueError("allow_bare_plural requires plural_class")
        if self.span_location and not self.span:
            raise ValueError("span_location requires a span slot")
        if self.span_requires_noun and not (self.span and self.span_head_number):
            raise ValueError("span_requires_noun needs a span with span_head_number")
        if self.simple_tense and self.type not in {"verb", "nonstate_verb"}:
            raise ValueError("simple_tense requires a verb slot")
        if self.span_blocks_infinitive_after and not self.span:
            raise ValueError("span_blocks_infinitive_after requires a span slot")
        if self.span_blocks_progressive and not self.span:
            raise ValueError("span_blocks_progressive requires a span slot")
        if self.singular_finite and (self.type not in {"verb", "nonstate_verb"}
                                     or self.bare_form or self.present_participle):
            raise ValueError("singular_finite requires a finite verb slot")
        if self.generation_names and (self.type not in {"name", "proper_name", "entity"} or self.generation_forms):
            raise ValueError("generation_names requires a name or entity slot")
        if self.generation_forms and (not self.slot or self.span and not self.elapsed_time or self.lit):
            raise ValueError("generation_forms requires a scalar slot")
        if self.lit is not None and self.cat is not None:
            # A closed grammatical choice, optionally captured. No other
            # slot constraint can be evaluated by the literal match path.
            extra = self.model_dump(exclude_defaults=True).keys() - {"lit", "cat", "slot", "generation_number", "consume_skipped", "role"}
            if not isinstance(self.lit, list) or extra or not self.cat:
                raise ValueError("a category-backed literal requires only an alternation, cat and optional slot")
            return self
        if self.operator_spelling is not None and (
            not isinstance(self.lit, list) or len(self.lit) != 2
            or self.operator_spelling not in self.lit or self.consume_skipped
        ):
            raise ValueError("operator_spelling requires two literal options including the full spelling")
        forms = [self.lit is not None, self.slot is not None, self.opt is not None]
        if sum(forms) != 1:
            raise ValueError("a match token is exactly one of lit/slot/opt")
        if self.generation_qualifier_cat and not (self.qualified or self.type == "qualified"):
            raise ValueError("generation_qualifier_cat requires a qualified slot")
        if self.generation_include and not self.opt:
            raise ValueError("generation_include requires an optional group")
        if self.generation_omit and (not self.opt or self.generation_include):
            raise ValueError("generation_omit requires an optional group without generation_include")
        if self.generation_word_count and (
            not (self.counted or self.type == "counted") or self.generation_currency_symbol
        ):
            raise ValueError("generation_word_count requires a counted noun without a currency symbol")
        if self.generation_currency_symbol and not (
            self.counted or self.type == "counted"
            or self.type == "number" and not self.word_form and not self.standalone
        ):
            raise ValueError("generation_currency_symbol requires a counted amount")
        if self.generation_literal is not None and (
            not isinstance(self.lit, list) or self.generation_literal not in self.lit
        ):
            raise ValueError("generation_literal requires a declared literal alternative")
        if self.context_role and (not self.slot or self.span):
            raise ValueError("context_role requires a scalar slot")
        if self.lookahead and self.lit is None:
            raise ValueError("lookahead requires a literal boundary")
        if self.opt and any(t.context_role or t.lookahead for t in self.opt):
            raise ValueError("clause context and boundaries must be top-level tokens")
        if self.span_head_number and not self.span:
            raise ValueError("span_head_number requires a span slot")
        if self.calendar_role and (not self.span or self.elapsed_time or self.temporal_adjunct):
            raise ValueError("calendar_role requires a dedicated span slot")
        if self.temporal_adjunct and (not self.span or self.elapsed_time):
            raise ValueError("temporal_adjunct requires a dedicated span slot")
        if self.elapsed_time and not self.span:
            raise ValueError("elapsed_time requires a span slot")
        if self.span:
            # a span slot captures a RUN of units; it is gated by span_blocks
            # (and by what the surrounding tokens demand), never by type/cat
            if self.slot is None:
                raise ValueError("`span` only qualifies a slot")
            if (
                self.type is not None
                or self.cat is not None
                or self.common_noun_cat is not None
                or self.bare
                or self.uncounted
                or self.counted
                or self.possessed
                or self.qualified
                or self.attributive_counted
                or self.qualifier_cat is not None
                or self.all_qualifiers
                or self.number is not None
                or self.standalone
                or self.integer
                or self.value_positive
                or self.value_min is not None
                or self.value_max is not None
                or self.fraction_within_whole
                or self.fraction_proper
                or self.generation_proper_fraction
                or self.word_fraction_within_whole
                or self.fraction_positive
                or self.generation_explicit_unit_fraction
                or self.explicit_unit_fraction
                or self.generation_all_numbers
                or self.referential
                or self.generation_referential
                or self.generation_indefinite
                or self.attributive_unit
                or self.generation_bare_reference
                or self.bare_reference_category is not None
                or self.determinerless_category is not None
                or self.bare_form
                or self.finite_form
            ):
                raise ValueError(
                    "a span slot takes no "
                    "type/cat/bare/counted/possessed/qualified/attributive_counted/"
                    "qualifier_cat/all_qualifiers/number/standalone/integer/value bounds/"
                    "fraction_within_whole/fraction_proper/generation_proper_fraction/"
                    "word_fraction_within_whole/"
                    "fraction_positive/generation_explicit_unit_fraction/"
                    "generation_all_numbers/"
                    "referential/generation_bare_reference/"
                    "determinerless_category/"
                    "common_noun_cat/bare_form/finite_form"
                )
        elif self.slot is not None and (self.type is None) == (self.cat is None):
            raise ValueError("a slot needs exactly one of type/cat")
        if self.counted and self.cat is None:
            raise ValueError("`counted` only qualifies a category-gated slot")
        if self.uncounted and (self.counted or self.type == "counted" or self.attributive_counted):
            raise ValueError("`uncounted` contradicts a counted slot")
        if self.unpossessed and (not self.cat or self.possessed):
            raise ValueError("unpossessed requires a category slot without possessed")
        if self.possessed and self.cat is None:
            raise ValueError("`possessed` only qualifies a category-gated slot")
        if self.qualified and self.cat is None:
            raise ValueError("`qualified` only qualifies a category-gated slot")
        if self.nominal_categories and self.type != "entity":
            raise ValueError("nominal_categories only qualifies an entity slot")
        if self.common_noun_cat is not None and self.type != "entity":
            raise ValueError(
                "`common_noun_cat` only qualifies a `type: entity` slot"
            )
        if self.counted and self.possessed:
            raise ValueError("a category slot cannot be both counted and possessed")
        # Counted qualified nominals are a genuine composed form ("3 large
        # bags"). The analyzer already preserves both the scalar and the
        # qualifier on one condensed unit; generation now mirrors that form.
        if self.allow_head_count and not self.attributive_counted:
            raise ValueError("allow_head_count requires attributive_counted")
        if self.attributive_counted and not (
            self.qualified or self.type == "qualified"
        ):
            raise ValueError(
                "`attributive_counted` requires a qualified noun slot"
            )
        if self.attributive_counted and (self.counted or self.possessed):
            raise ValueError(
                "`attributive_counted` cannot be counted or possessed"
            )
        if self.qualifier_cat is not None and not (
            self.qualified or self.type == "qualified"
        ):
            raise ValueError("`qualifier_cat` requires a qualified noun slot")
        if self.all_qualifiers and self.qualifier_cat is None:
            raise ValueError("`all_qualifiers` requires `qualifier_cat`")
        if self.possessed and self.qualified:
            raise ValueError("a category slot cannot be both possessed and qualified")
        if self.number is not None and self.slot is None:
            raise ValueError("`number` only qualifies a slot")
        if self.standalone and self.type != "number":
            raise ValueError(
                "`standalone` only qualifies a `type: number` slot"
            )
        if self.integer and self.type not in {"number", "counted"} and not self.counted:
            raise ValueError("`integer` only qualifies number or counted slots")
        if self.word_form and self.type != "number":
            raise ValueError("`word_form` only qualifies a `type: number` slot")
        if (
            self.value_positive or self.value_min is not None or self.value_max is not None
        ) and self.type not in {"number", "ratio", "counted"} and not self.counted:
            raise ValueError(
                "`value_positive`/`value_min`/`value_max` only qualify number, ratio, "
                "or counted slots"
            )
        if (
            self.value_min is not None
            and self.value_max is not None
            and self.value_min > self.value_max
        ):
            raise ValueError("`value_min` cannot exceed `value_max`")
        if self.fraction_within_whole and self.type != "fraction":
            raise ValueError(
                "`fraction_within_whole` only qualifies a `type: fraction` slot"
            )
        if self.allow_percent_endpoints and not self.fraction_proper:
            raise ValueError("`allow_percent_endpoints` requires `fraction_proper`")
        if self.fraction_proper and self.type != "fraction":
            raise ValueError(
                "`fraction_proper` only qualifies a `type: fraction` slot"
            )
        if self.generation_positive_count and self.type not in {"number", "counted"} and not self.counted:
            raise ValueError("generation_positive_count requires a number or counted noun")
        if self.generation_positive_fraction and self.type != "fraction":
            raise ValueError("generation_positive_fraction requires a fraction slot")
        if self.generation_proper_fraction and not (
            self.fraction_within_whole or self.fraction_positive
            or (self.type == "ratio" and self.value_positive)
        ):
            raise ValueError("`generation_proper_fraction` requires a bounded fraction or a positive ratio")
        if self.word_fraction_within_whole and self.type not in {"fraction", "ratio"}:
            raise ValueError(
                "`word_fraction_within_whole` only qualifies a "
                "`type: fraction` or `type: ratio` slot"
            )
        if self.fraction_positive and self.type != "fraction":
            raise ValueError(
                "`fraction_positive` only qualifies a `type: fraction` slot"
            )
        if self.generation_explicit_unit_fraction and self.type not in {"fraction", "ratio"}:
            raise ValueError(
                "`generation_explicit_unit_fraction` only qualifies a "
                "`type: fraction` or `type: ratio` slot"
            )
        if self.explicit_unit_fraction and self.type not in {"fraction", "ratio"}:
            raise ValueError(
                "`explicit_unit_fraction` only qualifies a "
                "`type: fraction` or `type: ratio` slot"
            )
        if self.generation_number and (not self.slot or self.number):
            raise ValueError("generation_number requires a number-neutral slot")
        if self.generation_all_numbers and (
            self.cat is None or self.number is not None
        ):
            raise ValueError(
                "`generation_all_numbers` requires a number-neutral "
                "category-gated slot"
            )
        if self.determined_plural and not self.referential:
            raise ValueError("determined_plural requires a referential slot")
        if self.referential and self.slot is None:
            raise ValueError("`referential` only qualifies a slot")
        if self.generation_referential and self.slot is None:
            raise ValueError("`generation_referential` only qualifies a slot")
        if self.generation_indefinite and not (self.referential or self.generation_referential):
            raise ValueError("generation_indefinite requires a referential slot")
        if self.attributive_unit and not (
            self.counted and self.number == "singular" and (self.bare or self.qualified)
        ):
            raise ValueError("attributive_unit requires a counted, singular unit or qualified head")
        if self.article_on_qualifier and not (self.counted and self.qualified):
            raise ValueError("article_on_qualifier requires a qualified count")
        if self.multiplier_cat and self.type not in {"ratio", "multiplier", "nonunit_multiplier"}:
            raise ValueError("multiplier_cat requires a multiplier or ratio")
        if self.generation_bare_reference and not self.referential:
            raise ValueError(
                "`generation_bare_reference` requires `referential: true`"
            )
        if self.bare_reference_category is not None and not self.referential:
            raise ValueError(
                "`bare_reference_category` requires `referential: true`"
            )
        if self.determinerless_category is not None and not self.referential:
            raise ValueError(
                "`determinerless_category` requires `referential: true`"
            )
        if self.enumeration_min_members != 1 and self.enumeration_cat is None:
            raise ValueError("enumeration_min_members requires enumeration_cat")
        if spec := self.generation_enumeration:
            if (not self.enumeration_cat or self.generation_name_pair
                    or spec.size < self.enumeration_min_members
                    or bool(spec.names) != (self.enumeration_cat == "name")
                    or bool(spec.shared_unit) != self.enumeration_shared_unit):
                raise ValueError("generation_enumeration must agree with the enumeration span")
        if self.generation_name_pair and (
            self.enumeration_cat != "name" or self.enumeration_min_members > 2
            or self.enumeration_counted or self.enumeration_qualified
        ):
            raise ValueError("generation_name_pair needs a plain name enumeration accepting two names")
        if self.enumeration_distinct_heads and (not self.enumeration_cat or self.enumeration_shared_unit):
            raise ValueError("distinct heads require an enumeration without a shared unit")
        if self.enumeration_counted and self.enumeration_cat is None:
            raise ValueError("enumeration_counted requires enumeration_cat")
        if self.enumeration_shared_unit and not self.enumeration_counted:
            raise ValueError("enumeration_shared_unit requires enumeration_counted")
        if self.enumeration_qualified and self.enumeration_cat is None:
            raise ValueError("enumeration_qualified requires enumeration_cat")
        if self.enumeration_cat is not None and not self.span:
            raise ValueError("enumeration_cat requires a span")
        if self.span_blocks is not None and not self.span:
            raise ValueError("`span_blocks` only qualifies a span slot")
        if self.bare and self.slot is None:
            raise ValueError("`bare` only qualifies a slot")
        if self.class_only and (self.slot is None or self.possessed or self.type == "possessed"):
            raise ValueError("`class_only` requires a non-possessed slot")
        if self.finite_form and self.slot is None:
            raise ValueError("`finite_form` only qualifies a slot")
        if self.finite_form and self.bare_form:
            raise ValueError("a verb slot cannot require both finite and bare form")
        if self.bare and self.type in ("possessed", "qualified"):
            # `possessed`/`qualified` are DEFINED by carrying an owner/qualifier,
            # which is exactly what `bare` forbids — the combination is always
            # false, so it is a authoring mistake, not a narrow gate.
            raise ValueError(f"`bare` contradicts type {self.type!r} (always false)")
        if self.bare and self.possessed:
            raise ValueError("`bare` contradicts `possessed` (always false)")
        if self.bare and self.qualified:
            raise ValueError("`bare` contradicts `qualified` (always false)")
        if self.consume_skipped and self.lit is None:
            raise ValueError("`consume_skipped` only qualifies a lit")
        if self.at_start and self.opt is not None:
            # An OPTIONAL sub-sequence that must sit at the start is either not
            # optional or not at the start — the anchor belongs on a token inside
            # the group, where it says something. Same rule as `bare` above: a
            # combination that can never mean what it looks like is an authoring
            # mistake, so it fails loudly at load rather than matching nothing.
            raise ValueError("`at_start` does not qualify an `opt` group")
        if self.type is not None and self.type not in SLOT_TYPES:
            raise ValueError(f"unknown slot type {self.type!r}")
        return self


class AttributeCompatibilityPredicate(StrictModel):
    """The descriptor and noun slots participating in a compatibility check."""

    attribute: str = Field(description="Slot name of the descriptor (adjective, comparative, preposition, or nominal modifier).")
    noun: str = Field(description="Slot name of the noun being modified or governed.")
    routes: tuple[str, ...] = Field(default=(), description="Optional whitelist of descriptor categories allowed to license this pair.")
    when_declared: bool = Field(default=False, description="When true, only enforce compatibility if the descriptor has at least one declared entry; undeclared descriptors remain open.")


class ModifierHostCompatibilityPredicate(StrictModel):
    """Relate an optional PP to a nominal or verbal host via adposition_roles."""

    modifier: str = Field(description="Slot name of the preposition introducing the PP.")
    host: str = Field(description="Slot name of the governing noun or verb host.")
    object: str | None = Field(default=None, description="Slot name of the PP object (required when host_type is 'verb').")
    host_type: Literal["noun", "verb"] = Field(default="noun", description="Whether host is a nominal ('noun') or verbal ('verb') PP host.")
    nominal_host: str | None = Field(default=None, description="Optional alternative nominal host slot permitted alongside a verbal host.")

    @model_validator(mode="after")
    def _different_slots(self) -> "ModifierHostCompatibilityPredicate":
        if self.host_type == "verb" and self.object is None:
            raise ValueError("a verbal modifier requires its object slot")
        slots = [self.modifier, self.host]
        if self.nominal_host is not None:
            if self.host_type != "verb":
                raise ValueError("nominal_host is an alternative to a verbal host")
            slots.append(self.nominal_host)
        if self.object is not None:
            slots.append(self.object)
        if len(slots) != len(set(slots)):
            raise ValueError(
                "modifier-host compatibility needs distinct role slots"
            )
        return self


class AdverbVerbCompatibilityPredicate(StrictModel):
    """Relate an optional adverb to the finite verb it modifies."""

    adverb: str = Field(description="Slot name of the adverbial modifier.")
    verb: str = Field(description="Slot name of the governing verb checked against adverb_verb_compatibility.")

    @model_validator(mode="after")
    def _different_slots(self) -> "AdverbVerbCompatibilityPredicate":
        if self.adverb == self.verb:
            raise ValueError(
                "adverb-verb compatibility needs distinct role slots"
            )
        return self


class BoundRequiresTypePredicate(StrictModel):
    """Require one slot type only when another optional slot was bound."""

    bound: str = Field(description="Optional controller slot whose presence activates this check.")
    slot: str = Field(description="Target slot that must satisfy the declared built-in type.")
    type: str = Field(description="Required built-in MatchToken.type when bound is present.")

    @model_validator(mode="after")
    def _known_type(self) -> "BoundRequiresTypePredicate":
        if self.type not in SLOT_TYPES:
            raise ValueError(f"unknown slot type {self.type!r}")
        return self


class BoundRequiresCategoryPredicate(StrictModel):
    """Require a slot category only when another optional slot was bound."""

    bound: str = Field(description="Optional controller slot whose presence activates this requirement.")
    slot: str = Field(description="Target slot that must belong to cat when bound is present.")
    cat: str = Field(description="Required category for the target slot.")
    bound_cat: str | None = Field(default=None, description="Optional category gate on bound: activate only when bound belongs to bound_cat.")
    allow_proper_name: bool = Field(default=False, description="Allow proper names to satisfy slot alongside common nouns in cat.")


class BoundRejectsCategoryPredicate(StrictModel):
    """Reject a slot category only when an optional slot was bound."""

    bound: str = Field(description="Optional controller slot whose presence activates this exclusion.")
    slot: str = Field(description="Target slot that must stay outside cat when bound is present.")
    cat: str = Field(description="Forbidden category for the target slot.")


class CategoryRequiresBoundPredicate(StrictModel):
    """Require an optional slot when another slot belongs to a category."""

    slot: str = Field(description="Trigger slot checked for membership in cat.")
    cat: str = Field(description="Category that triggers the requirement.")
    bound: str = Field(description="Optional slot that must be bound whenever slot is in cat.")

    @model_validator(mode="after")
    def _different_slots(self) -> "CategoryRequiresBoundPredicate":
        if self.slot == self.bound:
            raise ValueError(
                "category-requires-bound needs two different slots"
            )
        return self


class BoundRequiresFormPredicate(StrictModel):
    """Require verb morphology only when another optional slot was bound."""

    bound: str = Field(description="Optional controller slot (e.g., an auxiliary) whose presence activates this form check.")
    slot: str = Field(description="Verb slot whose morphology is constrained when bound is present.")
    form: Literal["bare", "finite"] = Field(description="Required verb form ('bare' or 'finite') when bound is present.")


class OwnerMatchesPredicate(StrictModel):
    """Require a determiner slot to be the possessed noun's exact owner."""

    owner: str = Field(description="Slot holding the expected possessive determiner or owner entity.")
    possessed: str = Field(description="Possessed noun slot whose condensed owner must match owner.")

    @model_validator(mode="after")
    def _different_slots(self) -> "OwnerMatchesPredicate":
        if self.owner == self.possessed:
            raise ValueError("owner matching needs two different slots")
        return self


class QualifierMatchesPredicate(StrictModel):
    """Require a qualified noun slot's qualifier to match another slot's lemma."""

    qualifier: str = Field(description="Slot supplying the expected qualifier lemma.")
    qualified: str = Field(description="Qualified noun slot whose retained qualifier must match qualifier.")

    @model_validator(mode="after")
    def _different_slots(self) -> "QualifierMatchesPredicate":
        if self.qualifier == self.qualified:
            raise ValueError("qualifier matching needs two different slots")
        return self


class PolarityCompatibilityPredicate(StrictModel):
    """Reject contradictory declared polarity within category scopes.

    Each slot is paired with the category subtree whose polarity counts.
    A slot with no polarity-bearing membership inside its scope is neutral.
    """

    slots: list[str] = Field(min_length=2, description="Slots whose declared polarities must not conflict.")
    categories: list[str] = Field(min_length=2, description="Parallel list of category subtrees scoping polarity lookup for each slot.")

    @model_validator(mode="after")
    def _parallel_scopes(self) -> "PolarityCompatibilityPredicate":
        if len(self.slots) != len(self.categories):
            raise ValueError(
                "polarity compatibility needs one category per slot"
            )
        if len(self.slots) != len(set(self.slots)):
            raise ValueError("polarity compatibility repeats a slot")
        return self


class ProportionalDeltaCompatibilityPredicate(StrictModel):
    """Keep a proportional decrease inside the non-negative domain.

    ``fraction`` supplies the magnitude and ``direction`` supplies a declared
    polarity inside ``direction_cat``. Positive deltas are unbounded; a
    negative delta may be at most one, because ``1 - fraction`` is the emitted
    relation factor.
    """

    fraction: str = Field(description="Slot supplying the fractional or percentage magnitude.")
    direction: str = Field(description="Slot supplying the increase/decrease direction word.")
    direction_cat: str = Field(description="Category subtree supplying polarity (+1/-1) for direction.")

    @model_validator(mode="after")
    def _different_slots(self) -> "ProportionalDeltaCompatibilityPredicate":
        if self.fraction == self.direction:
            raise ValueError(
                "proportional delta needs different fraction/direction slots"
            )
        return self


class VerbRoleCompatibilityPredicate(StrictModel):
    """Constrain lexical roles only for a declared trigger class (legacy rule-local predicate)."""

    verb: str = Field(description="Slot name of the trigger (usually the governing verb).")
    roles: list[str] = Field(min_length=1, description="Role slot names checked when the trigger is in verb_cat.")
    verb_cat: str = Field(description="Category on the trigger slot that activates this check.")
    role_cat: str | None = Field(default=None, description="Positive category required on every listed role slot (proper names allowed).")
    excluded_role_cat: str | None = Field(default=None, description="Negative category forbidden on every listed role slot (mutually exclusive with role_cat).")
    allow_plural_class: bool = Field(default=False, description="Allow plural comparison classes to satisfy a positive role_cat check.")
    allow_unbound_trigger: bool = Field(default=False, description="Skip cleanly if an optional trigger slot did not bind.")

    @model_validator(mode="after")
    def _valid_boundary(self) -> "VerbRoleCompatibilityPredicate":
        if len(self.roles) != len(set(self.roles)):
            raise ValueError("verb-role compatibility repeats a role slot")
        if (self.role_cat is None) == (self.excluded_role_cat is None):
            raise ValueError(
                "verb-role compatibility needs exactly one of "
                "role_cat/excluded_role_cat"
            )
        if self.allow_plural_class and self.role_cat is None:
            raise ValueError(
                "plural comparison classes require a positive role category"
            )
        return self


class VerbRolesCompatibilityPredicate(StrictModel):
    """Map construction slots onto category-owned semantic verb roles (CategoryDef.selectional_roles)."""

    verb: str = Field(description="Slot name of the governing verb supplying selectional_roles frames.")
    roles: dict[str, list[str]] = Field(description="Map from semantic role name (e.g., actor, theme, recipient) to the rule slot names filling that role.")
    frame_categories: list[str] = Field(default_factory=list, description="Optional list of verb categories to restrict or explicitly activate (required for explicit_frame_only verb families).")
    require_declared_frame: bool = Field(default=False, description="When true, require at least one matching category-owned frame to exist rather than leaving undeclared verbs open.")
    allow_proper_name: list[str] = Field(default_factory=list, description="Mapped slot names permitted to bind a proper name regardless of the role's common-noun category.")
    allow_plural_class: list[str] = Field(default_factory=list, description="Mapped slot names permitted to bind a plural comparison class.")
    allow_ellipsis: list[str] = Field(default_factory=list, description="Mapped slots permitted to be absent. Any explicit filler must satisfy the same frame.")
    allow_plural_pronoun: list[str] = Field(default_factory=list, description="Mapped slot names permitted to bind a plural group pronoun.")
    allow_unbound_trigger: bool = Field(default=False, description="Skip this check cleanly when an optional verb trigger slot did not bind.")

    @model_validator(mode="after")
    def _complete_unique_mapping(self) -> "VerbRolesCompatibilityPredicate":
        if not self.roles:
            raise ValueError("verb roles compatibility needs at least one role")
        slots: list[str] = []
        for role, mapped in self.roles.items():
            if not role or role.strip() != role:
                raise ValueError(
                    "verb roles compatibility role names must be non-empty and trimmed"
                )
            if not mapped:
                raise ValueError(
                    f"verb roles compatibility role {role!r} needs a slot"
                )
            if len(mapped) != len(set(mapped)):
                raise ValueError(
                    f"verb roles compatibility role {role!r} repeats a slot"
                )
            slots.extend(mapped)
        if len(slots) != len(set(slots)):
            raise ValueError("verb roles compatibility maps a slot twice")
        if len(self.frame_categories) != len(set(self.frame_categories)):
            raise ValueError(
                "verb roles compatibility repeats a frame category"
            )
        known = set(slots)
        for permission, declared in (
            ("proper-name", self.allow_proper_name),
            ("plural-class", self.allow_plural_class),
            ("plural-pronoun", self.allow_plural_pronoun),
            ("ellipsis", self.allow_ellipsis),
        ):
            if len(declared) != len(set(declared)):
                raise ValueError(
                    f"verb roles compatibility repeats a {permission} slot"
                )
            unknown = set(declared) - known
            if unknown:
                raise ValueError(
                    f"verb roles compatibility {permission} permission names "
                    f"unmapped slots {sorted(unknown)!r}"
                )
        return self


class MeasureHolderCompatibilityPredicate(StrictModel):
    """Require every holder to bear the dimension named by a measure."""

    measure: str = Field(description="Slot name of the measured unit or dimension noun.")
    fallback_measure: str | None = Field(default=None, description="Measure slot inherited only if the primary slot is elided.")
    attribute: str | None = Field(default=None, description="Optional descriptor slot selecting the active route for polysemous measures (e.g., older vs. longer for year).")
    holders: list[str] = Field(min_length=1, description="Holder slot names that must be licensed to bear measure.")
    allow_proper_name: bool = Field(default=False, description="Permit proper names in holder slots.")
    proper_name_measure_categories: list[str] = Field(default_factory=list, description="Restrict allow_proper_name to measures in these categories.")
    when_declared: bool = Field(default=False, description="Enforce only when measure has a declared holder boundary; undeclared measures stay open.")

    def measure_slot(self, bound) -> str:
        if self.fallback_measure and self.measure not in bound:
            return self.fallback_measure
        return self.measure

    @model_validator(mode="after")
    def _unique_holders(self) -> "MeasureHolderCompatibilityPredicate":
        if len(self.holders) != len(set(self.holders)):
            raise ValueError("measure-holder compatibility repeats a holder")
        if self.measure in self.holders:
            raise ValueError(
                "measure-holder compatibility cannot reuse the measure as a holder"
            )
        if self.attribute is not None and self.attribute in {
            self.measure,
            *self.holders,
        }:
            raise ValueError(
                "measure-holder compatibility cannot reuse its attribute slot"
            )
        if self.proper_name_measure_categories and not self.allow_proper_name:
            raise ValueError(
                "proper-name measure categories require allow_proper_name"
            )
        if len(self.proper_name_measure_categories) != len(
            set(self.proper_name_measure_categories)
        ):
            raise ValueError(
                "measure-holder compatibility repeats a proper-name measure category"
            )
        return self


class PartitiveCompatibilityPredicate(StrictModel):
    """Require a measure and its 'of' complement to form a licensed pair."""

    use_qualifier: bool = Field(default=False, description="Check the unit in an attributive size instead of the container head.")
    measure: str = Field(description="Slot name of the measure or container head (left of 'of').")
    substance: str = Field(description="Slot name of the substance or material complement (right of 'of').")

    @model_validator(mode="after")
    def _distinct_slots(self) -> "PartitiveCompatibilityPredicate":
        if self.measure == self.substance:
            raise ValueError(
                "partitive compatibility needs distinct measure/substance slots"
            )
        return self


class DistinctFromOwnerPredicate(StrictModel):
    """Keep an entity distinct from a possessed noun's declared owner."""

    entity: str = Field(description="Entity slot that must not match the possessed noun's owner.")
    possessed: str = Field(description="Possessed noun slot supplying the condensed owner to exclude.")

    @model_validator(mode="after")
    def _different_slots(self) -> "DistinctFromOwnerPredicate":
        if self.entity == self.possessed:
            raise ValueError(
                "entity/possessed owner comparison needs two different slots"
            )
        return self


class SameCategoryMembershipPredicate(StrictModel):
    """Require several slots to agree on membership in one category.

    Slots need not share a lemma. Apples/oranges are both
    non-temporal and mornings/afternoons are both temporal; a mixed pair
    fails. Shared absence is category agreement, not evidence of compatible
    pronoun forms; those use positive anaphoric paradigm declarations.
    """

    slots: list[str] = Field(min_length=2, description="Slots that must either all belong to cat or all stay outside cat.")
    cat: str = Field(description="Category checked for uniform membership across slots.")
    # Outside the declared alternation, require an exact repeat.
    same_lemma_outside: bool = Field(default=False, description="When slots are outside cat, also require them to share the exact same lemma.")

    @model_validator(mode="after")
    def _unique_slots(self) -> "SameCategoryMembershipPredicate":
        if len(self.slots) != len(set(self.slots)):
            raise ValueError("category membership agreement repeats a slot")
        return self


class DistinctAttributePredicate(StrictModel):
    """Require bound slots to carry distinct values for one pack attribute."""

    slots: list[str] = Field(min_length=2, description="Slots whose values for attr must all differ.")
    attr: str = Field(min_length=1, description="Pack-declared category/word attribute name compared across slots.")

    @model_validator(mode="after")
    def _unique_slots(self) -> "DistinctAttributePredicate":
        if len(self.slots) != len(set(self.slots)):
            raise ValueError("distinct attribute predicate repeats a slot")
        return self


class UnboundRequiresCategoryPredicate(StrictModel):
    """Require a slot to belong to `cat` whenever optional `unbound` is absent."""

    unbound: str = Field(description="Optional slot whose absence activates this category requirement.")
    slot: str = Field(description="Target slot that must belong to cat when unbound did not bind.")
    cat: str = Field(description="Required category for slot when unbound is omitted.")

    @model_validator(mode="after")
    def _different_slots(self) -> "UnboundRequiresCategoryPredicate":
        if self.unbound == self.slot:
            raise ValueError(
                "unbound category requirement needs two different slots"
            )
        return self


class CategoryContainsPredicate(StrictModel):
    """Require a collection slot to name a category containing member slots."""

    collection: str = Field(description="Slot whose lemma names the enclosing category.")
    members: list[str] = Field(min_length=1, description="Member slots that must belong to the category named by collection.")

    @model_validator(mode="after")
    def _distinct_roles(self) -> "CategoryContainsPredicate":
        if len(self.members) != len(set(self.members)):
            raise ValueError("category containment repeats a member slot")
        if self.collection in self.members:
            raise ValueError(
                "category containment cannot reuse its collection as a member"
            )
        return self


class TextPrefixSplitPredicate(StrictModel):
    """Validate the source spelling against an explicit component layout."""

    text: str = Field(description="Slot holding the full compound text string to validate.")
    prefix: str = Field(description="Slot supplying the expected leading prefix component.")
    prefix_attr: Literal["lemma", "owner", "written"] = Field(default="lemma", description="Which attribute of prefix ('lemma', 'owner', or 'written') is matched against text.")
    layout: Literal["two-part", "capitalized-tail"] = Field(default="two-part", description="Expected surface layout of the remainder after the prefix.")


class UnmarkedPresentPredicate(StrictModel):
    verb: str
    complement: str
    required: bool


class WherePredicate(StrictModel):
    """Closed set of cross-slot constraints (declare exactly one predicate per list item)."""

    same_lemma: list[str] | None = Field(default=None, description="Require all named single-unit slots to share the same canonical lemma.")
    unmarked_present: UnmarkedPresentPredicate | None = Field(
        default=None, description="Select or exclude a simple present with no overt time anchor in its complement.",
    )
    preceding_verb_category: dict[str, str] | None = Field(default=None, description="Require a preceding verb category. Optional subject=shared requires a coordinated predicate with no overt subject.")
    same_surface: list[str] | None = Field(default=None, description="Require all named single-unit slots to share the exact same case-insensitive written surface.")
    text_prefix_split: TextPrefixSplitPredicate | None = Field(default=None, description="Validate a text slot's spelling against an explicit prefix/layout split.")
    same_number: list[str] | None = Field(default=None, description="Require all named slots to carry explicit, identical singular/plural grammatical number.")
    same_category_membership: SameCategoryMembershipPredicate | None = Field(default=None, description="Require named slots to either all belong to a category or all stay outside it (optionally requiring same lemma outside).")
    number_compatible: list[str] | None = Field(default=None, description="Reject explicit singular/plural conflicts across named slots while allowing number-neutral forms (such as English past tense).")
    bound_requires_type: BoundRequiresTypePredicate | None = Field(default=None, description="Require a target slot to satisfy a built-in type only when an optional controller slot bound.")
    bound_requires_category: BoundRequiresCategoryPredicate | None = Field(default=None, description="Require a target slot to belong to a category only when an optional controller slot bound (optionally gated by bound_cat).")
    bound_rejects_category: BoundRejectsCategoryPredicate | None = Field(default=None, description="Reject a target slot category when an optional controller slot bound.")
    category_requires_bound: CategoryRequiresBoundPredicate | None = Field(default=None, description="Require an optional slot to be bound whenever another slot belongs to the named category.")
    unbound_requires_category: UnboundRequiresCategoryPredicate | None = Field(default=None, description="Require a slot to belong to a category whenever an optional slot was omitted.")
    distinct_attribute: DistinctAttributePredicate | None = Field(default=None, description="Require named slots to carry distinct values for a pack-declared numeric attribute (e.g., projection_axis).")
    subset_counts: list[str] | None = Field(default=None, min_length=2, max_length=2, description="A population count and the count of a subset of that population.")
    fits_period: list[str] | None = Field(default=None, min_length=2, max_length=3, description="A duration, its enclosing period and optionally an additional duration multiplier.")
    smaller_unit: list[str] | None = Field(default=None, description="Require [smaller, larger] unit slots to convert strictly inside each other via pack conversions (e.g., day < week).")
    less_than: list[str] | None = Field(default=None, description="Require the first slot's numeric or ordinal value to be strictly less than the second slot's.")
    whole_partition: tuple[str, str, str] | None = Field(default=None, description="A population and two successive shares of its remainder must produce integral counts.")
    whole_product: tuple[str, str] | None = Field(default=None, description="Require two numeric slots (e.g., population and share) whose product is a whole integer.")
    bound_requires_form: BoundRequiresFormPredicate | None = Field(default=None, description="Require bare or finite verb morphology when an optional auxiliary/controller slot bound.")
    owner_matches: OwnerMatchesPredicate | None = Field(default=None, description="Require a determiner slot to match a possessed noun's exact owner.")
    qualifier_matches: QualifierMatchesPredicate | None = Field(default=None, description="Require a qualified noun slot's retained qualifier to match another slot's lemma.")
    polarity_compatible: PolarityCompatibilityPredicate | None = Field(default=None, description="Reject contradictory declared polarities across paired slot/category scopes.")
    proportional_delta_compatible: (
        ProportionalDeltaCompatibilityPredicate | None
    ) = Field(default=None, description="Keep a proportional decrease (1 + fraction * sign(dir)) non-negative by bounding negative deltas to <= 1.")
    same_presence: list[str] | None = Field(default=None, description="Require all named optional slots to be either all bound or all omitted together.")
    mutually_exclusive: list[str] | None = Field(default=None, description="Allow at most one of the named optional slots to bind.")
    verb_role_compatible: VerbRoleCompatibilityPredicate | None = Field(default=None, description="Legacy rule-local check: when a trigger belongs to verb_cat, require/exclude role_cat on named role slots.")
    verb_roles_compatible: VerbRolesCompatibilityPredicate | None = Field(default=None, description="Validate construction slots against category-owned selectional_roles frames on the governing verb.")
    measure_holder_compatible: (
        MeasureHolderCompatibilityPredicate | None
    ) = Field(default=None, description="Require holder slots to be licensed to bear the measure slot via measure_holder_compatibility.")
    partitive_compatible: PartitiveCompatibilityPredicate | None = Field(default=None, description="Require measure and substance slots to form a licensed pair in partitive_measure_compatibility.")
    same_phrase: list[str] | None = Field(default=None, description="Require identical rendered phrase values across named slots (including span slots).")
    distinct: list[str] | None = Field(default=None, description="Require named slots to denote distinct lemmas/identities.")
    category_nonoverlap: list[str] | None = Field(
        default=None, min_length=2, description="Prevent an unqualified category/member pair (e.g., animal vs. hamster) from appearing across the named slots."
    )
    category_contains: CategoryContainsPredicate | None = Field(default=None, description="Require the collection slot to name a category that contains every member slot.")
    distinct_owner: list[str] | None = Field(default=None, description="Require all named possessed slots to carry distinct non-empty possessive owners.")
    distinct_from_owner: DistinctFromOwnerPredicate | None = Field(default=None, description="Require an entity slot to be distinct from a possessed noun's declared owner.")
    attribute_compatible: AttributeCompatibilityPredicate | None = Field(default=None, description="Require a descriptor slot to be licensed for a noun slot in attribute_compatibility.")
    modifier_host_compatible: ModifierHostCompatibilityPredicate | None = Field(default=None, description="Require an optional PP modifier to be licensed for its nominal or verbal host via adposition_roles.")
    adverb_verb_compatible: AdverbVerbCompatibilityPredicate | None = Field(default=None, description="Require an optional adverb slot to be licensed for the bound verb via adverb_verb_compatibility.")
    distinct_measure: list[str] | None = Field(default=None, description="Like distinct, but also considers retained noun qualifiers so 'green apples' and 'red apples' stay distinct.")
    name_count: dict[str, int] | None = Field(default=None, description="Require an exact count of distinct proper names in the sentence (e.g., {exactly: 2}).")
    absent: dict[str, str] | None = Field(default=None, description="Require that no word in the sentence belongs to the named category ({cat: name}).")
    slot_not_category: dict[str, str] | None = Field(default=None, description="Forbid a specific bound slot from belonging to the named category ({slot: name, cat: name}). Use sparingly; prefer positive frames.")
    unbound: list[str] | None = Field(default=None, description="Require all named optional slots to remain unbound (structural negative lookahead).")

    @model_validator(mode="after")
    def _one(self) -> "WherePredicate":
        if (
            self.category_nonoverlap is not None
            and len(self.category_nonoverlap)
            != len(set(self.category_nonoverlap))
        ):
            raise ValueError("category nonoverlap repeats a slot")
        set_ = [
            v for v in (
                self.same_lemma, self.same_surface, self.text_prefix_split, self.same_number,
                self.preceding_verb_category, self.unmarked_present,
                self.same_category_membership, self.number_compatible,
                self.bound_requires_type, self.bound_requires_category,
                self.bound_rejects_category,
                self.category_requires_bound,
                self.unbound_requires_category,
                self.distinct_attribute,
                self.smaller_unit, self.fits_period, self.subset_counts,
                self.less_than, self.whole_product, self.whole_partition,
                self.bound_requires_form, self.polarity_compatible,
                self.owner_matches,
                self.qualifier_matches,
                self.proportional_delta_compatible,
                self.same_presence,
                self.mutually_exclusive,
                self.verb_role_compatible,
                self.verb_roles_compatible,
                self.measure_holder_compatible,
                self.partitive_compatible,
                self.same_phrase,
                self.distinct,
                self.category_nonoverlap,
                self.category_contains,
                self.distinct_owner, self.distinct_from_owner,
                self.attribute_compatible,
                self.modifier_host_compatible,
                self.adverb_verb_compatible,
                self.distinct_measure,
                self.name_count, self.absent, self.unbound,
                self.slot_not_category,
            )
            if v is not None
        ]
        if len(set_) != 1:
            raise ValueError("exactly one predicate per where item")
        if self.smaller_unit is not None and len(self.smaller_unit) != 2:
            raise ValueError("`smaller_unit` needs exactly 2 slots [smaller, larger]")
        if self.less_than is not None and len(self.less_than) != 2:
            raise ValueError("`less_than` needs exactly 2 slots [left, right]")
        return self


class AttributionSlots(StrictModel):
    """Optional roles attached to the occurrence of a stated effect."""

    predicate: str = Field(description="Slot name of the event verb or predicate.")
    actor: str | None = Field(default=None, description="Slot name of the event actor/agent.")
    recipient: str | None = Field(default=None, description="Slot name of the event recipient or target participant.")
    transfer_source: str | None = Field(default=None, description="Source participant when the recipient is the actor.")
    site: tuple[str, str] | None = Field(default=None, description="Pair of [preposition_slot, location_slot] naming where the event occurred.")
    observation: tuple[str, str] | None = Field(default=None, description="Local [preposition, object] restricting only this quantity in time or place.")
    recipient_count: str | None = Field(default=None, description="Slot name supplying an explicit count for the recipient.")
    period: str | None = Field(default=None, description="Slot name of the recurring or bounding time period.")
    subject: str | None = Field(default=None, description="Slot name of the grammatical subject when distinct from actor.")
    reason: tuple[str, str] | None = Field(default=None, description="Pair of [start_slot, end_slot] delimiting a causal/purpose span.")
    elapsed_time: str | None = Field(default=None, description="Slot name of an elapsed_time span attached to the event.")
    elapsed_anchors: list[str] = Field(default_factory=list, description="Anchor slot names referenced by elapsed_time.")
    event_kind: str | None = Field(default=None, description="Optional semantic label classifying the attributed event.")
    reason_tail: str | None = Field(default=None, description="Trailing slot name inside the reason clause.")
    reason_actor: str | None = Field(default=None, description="Actor slot inside the reason clause.")
    reason_predicate: str | None = Field(default=None, description="Predicate slot inside the reason clause.")
    reason_entities: list[str] = Field(default_factory=list, description="Entity slots referenced inside the reason clause.")


class FactEmit(StrictModel):
    fact: Literal[
        "declaration",
        "batch_evidence", "cohort_discount", "activity_account_evidence", "region_evidence", "specification_evidence", "population_evidence", "mixture_evidence", "proportional_base_evidence",
        "account_entry",
        "text_value", "text_prefix_split",
        "commercial_term",
        "allocation_ratio", "allocation_group", "indexed_path_evidence", "measured_component",
        "inventory_scope", "inventory_withdrawal",
        "journey_leg", "journey_schedule", "journey_extra", "journey_pace",
        "accumulation_window", "earning_rate", "service_scope", "purchase_endpoint",
        "event_cadence", "sequence_total", "sequence_step",
        "rate_threshold", "rate_premium", "repeated_activity_duration",
        "resource_allocation", "resource_balance", "expenditure", "activity_duration", "bounded_activity_inquiry", "age_at_year",
        "task_completion_duration",
        "rate_scope", "quantity", "relation", "contribution",
        "membership", "subset", "predication", "collection_context", "collection_attribute", "quantity_event_context",
        "before", "collection_claim", "fraction_quantity", "rest_quantity", "partition_quantity",
        "partition_aggregate_share",
        "sequential_partition", "sequential_partition_prefix",
        "sequential_partition_remainder", "sequential_partition_initial_share",
        "sequential_partition_remaining_share", "ratio_quantity", "goal",
        "group_total", "rate", "price", "discount",
        "percent_change", "atom", "generic", "quantified", "quantified_quantity",
        "quantified_adjustment",
        "class_refinement", "conditional",
        "disjunction", "equivalence", "quantified_disjunction", "existential",
        "verbal_relation", "location_event", "location_constraint",
        "location_transition_absence",
        "spatial_placement", "measured_content_change", "container_content",
        "container_capacity_inquiry", "container_capacity_observation",
        "totality_transfer", "totality_event",
        "semantic_graph_node", "semantic_graph_edge",
        "alias", "enumerated_disjunction",
        "disjunctive_conditional", "ground_conditional",
        "positive_ground_conditional", "group_claim",
    ] = Field(description="Closed fact kind emitted into the FactStore (put caret on the value to inspect its payload fields).")
    participation: Literal["collective", "distributive", "reciprocal", "ambiguous"] | None = Field(
        default=None, description="Predicate distribution over an explicitly matched plural subject.",
    )
    total_item: str | None = Field(default=None, description="Counted slot whose clause supplies a total's action and named holders.")
    bare_class: Literal[
        "copular", "verbal", "relative", "disjunction", "location", "possession",
        "practice", "occurrence",
    ] | None = Field(
        default=None, description="Defer an unquantified class reading to the project's explicit policy.",
    )
    fields: dict[str, str | float | bool] = Field(default_factory=dict, description="Fact-specific payload fields using '{slot}' templates or arithmetic expressions (may also be written directly alongside fact).")
    each: str | None = Field(default=None, description="Span slot name for per-item emission: emits one fact per comma/conjunction segment bound as '{item}'.")
    options_from: str | None = Field(default=None, description="Span slot name for whole-list emission into enumerated_disjunction (emits only if segment count matches count).")
    temporal_perspective: str | None = Field(default=None, description="Evidence time ('present', 'past', 'future', or '{verb.surface}'). Invariant logic classifications can declare 'timeless'.")
    attribution: AttributionSlots | None = Field(default=None, description="Optional event attribution metadata linking predicate, actor, recipient, site, period, or reason slots.")
    distributive: bool = Field(default=False, description="Marks a quantity or rate emission as a distributive class quota rather than a single instance holding.")
    container_count: bool = Field(default=False, description="Marks a quantity emission as a count of packages/containers.")
    when_bound: str | None = Field(default=None, description="Emit this fact only when the named optional slot bound in the match.")

    model_config = ConfigDict(extra="allow")

    @model_validator(mode="after")
    def _collect_extra(self) -> "FactEmit":
        if self.fact == "group_claim" and not self.participation:
            raise ValueError("a group_claim must declare participation")
        if self.participation and self.fact not in {"group_claim", "batch_evidence"}:
            raise ValueError("participation needs a group claim or a group batch")
        if self.total_item and self.fact != "group_total":
            raise ValueError("total_item needs a group_total emission")
        if self.bare_class:
            expected = {"relative": "conditional", "disjunction": "quantified_disjunction",
                        "occurrence": "existential"}.get(
                self.bare_class, "quantified")
            if self.fact != expected or self.each or self.options_from:
                raise ValueError(f"bare_class requires a single {expected} emission")
        if self.distributive and self.fact not in {"quantity", "rate"}:
            raise ValueError("distributive provenance is valid only for quantity or rate facts")
        if self.container_count and self.fact != "quantity":
            raise ValueError("container_count provenance is valid only for quantity facts")
        if self.model_extra:
            self.fields = {**self.fields, **self.model_extra}
        if self.fact == "collection_claim":
            kind = self.fields.get("kind")
            counted = {"part", "fraction", "count", "exhaustive-count", "bound", "exclusion"}
            if kind not in counted | {"entire", "empty", "empty-pair", "remainder"}:
                raise ValueError("unknown collection selector")
            if (kind in counted) != (self.fields.get("value") is not None):
                raise ValueError("the collection selector and its numeric operand disagree")
            if kind == "bound" and not self.fields.get("marker"):
                raise ValueError("a collection bound requires its direction marker")
            if bool(self.fields.get("credit")) != bool(self.fields.get("recipient")):
                raise ValueError("a collection transfer requires both credit and recipient")
        return self


class GenerationContextSentence(StrictModel):
    """One declarative support sentence surrounding a generated target."""

    sentence: list[MatchToken] = Field(min_length=1, description="Ordered MatchToken sequence realized as a contextual support sentence.")
    where: list[WherePredicate] = Field(default_factory=list, description="Cross-slot predicates enforced when generating this support sentence.")


class TargetCategoryMembershipLink(StrictModel):
    """Align a context slot's membership in `cat` with a target slot."""

    context_slot: str = Field(min_length=1, description="Slot in a before/after context sentence.")
    target_slot: str = Field(min_length=1, description="Slot in the target rule whose membership in cat must match context_slot.")
    cat: str = Field(min_length=1, description="Category whose membership is synchronized between context_slot and target_slot.")


class GenerationHost(GenerationContextSentence):
    """An independently evidenced construction in the target sentence."""

    rule_id: str | None = Field(default=None, min_length=1)
    attachment_role: str | None = Field(default=None, min_length=1, description="Required role of an event-bound adposition.")
    object_slot: str | None = Field(default=None, min_length=1, description="Target slot bound as object of the adposition.")
    repeat: list[str] = Field(default_factory=list, description="Bindings shared with preceding discourse.")
    relation: Literal["preceding_verb", "list", "clause", "antecedent", "report", "quantity", "preposition"] = "preceding_verb"
    members: list[str] = Field(default_factory=list, description="Ordered premise ids of preceding entries after the list header.")
    shared_member_units: list[str] = Field(default_factory=list, description="Counted slots that must retain the same unit across list entries.")

    @model_validator(mode="after")
    def _evidence_source(self) -> "GenerationHost":
        folded = self.relation in {"quantity", "preposition"}
        if folded == bool(self.rule_id):
            raise ValueError("specify exactly one host premise or a folded event")
        if bool(self.attachment_role) != bool(self.object_slot):
            raise ValueError("an attachment needs both a role and an object slot")
        if self.attachment_role and not folded:
            raise ValueError("an attachment role requires a folded event")
        if self.relation == "preposition" and not self.attachment_role:
            raise ValueError("a preposition host requires an attachment role")
        if (self.members or self.shared_member_units) and self.relation != "list":
            raise ValueError("only a list host can declare preceding members")
        if any(not member or member == self.rule_id for member in self.members):
            raise ValueError("list members need premise ids distinct from the header")
        return self


class GenerationQuestion(StrictModel):
    """An ask governing one question-local inventory."""

    rule_id: str = Field(min_length=1)
    bindings: dict[str, str] = Field(default_factory=dict)
    identities: dict[str, str] = Field(default_factory=dict, description="Ask slot to premise slot identity.")
    measures: dict[str, Literal["largest", "smallest"]] = Field(
        min_length=1, description="Ask slot to the measure of a unique extreme counted quantity.",
    )

    @model_validator(mode="after")
    def _distinct_roles(self) -> "GenerationQuestion":
        slots = [*self.bindings, *self.identities, *self.measures]
        if len(slots) != len(set(slots)):
            raise ValueError("a governing question slot needs exactly one binding")
        return self


class GenerationContextDef(StrictModel):
    """Minimum adjacent discourse required to review a contextual rule."""

    host: GenerationHost | None = None
    question: GenerationQuestion | None = None
    before: list[GenerationContextSentence] = Field(default_factory=list, description="Support sentences realized before the target sentence during generation.")
    after: list[GenerationContextSentence] = Field(default_factory=list, description="Support sentences realized after the target sentence during generation.")
    required_fact_counts: dict[str, int] = Field(default_factory=dict, description="Minimum emitted fact counts ({fact_kind: count}) required for generated context validity.")
    # A generated comparison of discrete counts must have whole solutions.
    positive_integral_quantities: bool = Field(default=False, description="Require generated discrete count comparisons to yield positive whole-number solutions.")
    # Context fillers may need the same lexical identity as a target slot while
    # realizing a different surface shape.  For example, target `bags` links
    # to contextual counted `3 large bags`; a surface lock would be impossible,
    # but an identity lock preserves the shared package head generically.
    preserve_qualifiers: list[str] = Field(default_factory=list, description="Context slots whose identity links must also preserve the target noun modifier.")
    target_owner_links: dict[str, str] = Field(default_factory=dict, description="Bind context slots to the explicit owner of a possessed target.")
    target_surface_links: dict[str, str] = Field(default_factory=dict, description="Repeat a complete target binding in context, including ordered lists.")
    target_identity_links: dict[str, str] = Field(default_factory=dict, description="Map {context_slot: target_slot} to share canonical lexical identity across sentences.")
    # Counted context slot -> fractional target slot. Sample a whole
    # population whose stated share is an integer number of members.
    whole_partition: tuple[str, str, str] | None = Field(default=None, description="Context population and ordered share slots in the target or support sentences.")
    target_integral_share_links: dict[str, str] = Field(default_factory=dict, description="Map {counted_context_slot: target_fraction_slot} so the fractional share yields an integer count.")
    target_category_membership_links: list[TargetCategoryMembershipLink] = Field(
        default_factory=list,
        description="Category membership alignment constraints linking context slots to target slots.",
    )
    target_commas_after: list[str] = Field(default_factory=list, description="Target slot names after which generation inserts a comma.")

    def missing_fact_counts(self, facts: Iterable[object]) -> dict[str, int]:
        """Use the same admitted-fact minimum for generation and example replay."""
        actual = Counter(
            "".join(
                ("_" + char.lower()) if char.isupper() else char
                for char in type(fact).__name__
            ).lstrip("_")
            for fact in facts
        )
        return {
            kind: required - actual[kind]
            for kind, required in self.required_fact_counts.items()
            if actual[kind] < required
        }

    @model_validator(mode="after")
    def _has_context(self) -> "GenerationContextDef":
        if self.question and (self.before or self.after or self.host):
            raise ValueError("a governing question requires one local premise")
        if not self.before and not self.after and not self.host and not self.question:
            raise ValueError("generation context needs a before or after sentence, a host or a question")
        if self.host:
            prefix = declared_match_tokens({"sentence": self.host.sentence})
            prior = declared_match_tokens({i: item.sentence for i, item in enumerate(self.before)})
            if not set(self.host.repeat) <= prefix.keys() & prior.keys():
                raise ValueError("host repeat needs a binding in both the prefix and preceding context")
        if any(count < 1 for count in self.required_fact_counts.values()):
            raise ValueError("required contextual fact counts must be positive")
        if any(
            not context_slot or not target_slot
            for context_slot, target_slot in self.target_identity_links.items()
        ):
            raise ValueError("context identity links need non-empty slot names")
        return self


def declared_match_tokens(match) -> dict[str, MatchToken]:
    declared = {}
    pending = [token for sequence in match.values() for token in sequence]
    while pending:
        token = pending.pop()
        if isinstance(token, list):
            pending.extend(token)
            continue
        pending.extend(token.opt or ())
        if token.slot is not None:
            declared[token.slot] = token
    return declared


def _validate_sense_selection(selected, declared) -> None:
    if len(selected) != len(set(selected)):
        raise ValueError('sense selection slots must be unique')
    for slot in selected:
        token = declared.get(slot)
        if token is None or not token.cat or token.span:
            raise ValueError('sense selection requires a named, category-gated single-unit slot')


class RateObject(StrictModel):
    """License an omitted object only under a unique matching activity rate."""

    actor: str = Field(description="Slot name of the actor performing the activity.")
    predicate: str = Field(description="Slot name of the activity verb whose omitted object is licensed by an established rate.")
    standalone: str = Field(description="Slot name of the standalone duration or frequency span.")


class GenerationQuantity(StrictModel):
    """A sampling preference over an existing numeric domain, never a reader bound."""

    slot: str
    when: dict[str, str] = Field(default_factory=dict, description="Earlier slots and their controlling categories.")
    unit: str | None = Field(default=None, description="Only for size modifiers in this unit category.")
    min: int | None = None
    max: int | None = None
    values: list[int] | None = None

    @model_validator(mode="after")
    def _domain(self) -> "GenerationQuantity":
        if self.values is not None:
            if not self.values or self.min is not None or self.max is not None:
                raise ValueError("supply preferred values or a range")
        elif self.min is None and self.max is None:
            raise ValueError("a quantity preference needs a range or values")
        elif self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("empty quantity preference range")
        return self

    def accepts(self, value: float | None) -> bool:
        return (value is not None and (self.min is None or value >= self.min)
                and (self.max is None or value <= self.max)
                and (self.values is None or value in self.values))


class GenerationProfile(StrictModel):
    """A single coherent set of choices drawn together for a realization."""

    slots: dict[str, str] = Field(min_length=1, description="Slot to preferred category, if present.")
    qualifiers: dict[str, str] = Field(default_factory=dict, description="Qualified slot to preferred modifier category.")
    quantities: list[GenerationQuantity] = Field(default_factory=list, description="Further narrow numeric samples within this profile.")


class PatternRule(StrictModel):
    """One declarative premise reading rule matching analyzed sentence units and emitting facts."""

    generation_minimum_counts: int = Field(default=0, ge=0, description="Minimum number of positive whole quantities that a self-contained generated example must establish.")
    id: str = Field(description="Unique namespaced rule identifier (e.g., arithmetic/anchored-relation).")
    object_from_rate: RateObject | None = Field(default=None, description="License an omitted object only when a unique matching activity rate exists in discourse.")
    phase: Literal["read", "post-saturation"] = Field(default="read", description="Pipeline phase in which this rule runs ('read' during sentence reading or 'post-saturation' after synthesis).")
    generation: Literal[
        "premise", "contextual", "reader-only", "safety"
    ] = Field(default="premise", description="How Designer generation treats this rule: standalone premise, contextual (with generation_context), reader-only, or safety trap.")
    generation_context: GenerationContextDef | None = Field(default=None, description="Adjacent before/after discourse context required when generation is 'contextual'.")
    description: str | None = Field(default=None, description="Human-readable explanation of the grammatical construction and semantic contract.")
    question_assumption: bool | Literal["retained"] = Field(
        default=False, description="Allow a question-local premise. A retained introduction belongs to its grammar.",
    )
    question_role: Literal["condition", "policy", "event", "state"] = "condition"
    question_consumers: list[str] = Field(default_factory=list, description="Consumers accepting this complete premise after a question connector.")
    overlapping: bool = Field(default=False, description="Advance one unit past match start rather than past the full match, allowing adjacent chain matches.")
    sentence_initial: bool = Field(default=False, description="Anchor the entire pattern to the beginning of the sentence, including leading optional tokens.")
    match: dict[Literal["sentence", "sentences", "question"], list[MatchToken] | list[list[MatchToken]]] = Field(description="Ordered sequence of MatchTokens matched against analyzed/condensed units.")
    where: list[WherePredicate] = Field(default_factory=list, description="Cross-slot structural, agreement, and lexical compatibility predicates enforced at match time.")
    generation_profiles: list[GenerationProfile] = Field(default_factory=list, description="Alternative groups of compatible sampling preferences. Choose one per attempt without adding optional slots.")
    generation_quantities: list[GenerationQuantity] = Field(default_factory=list, description="Sampling ranges or preferred values for numeric slots, optionally conditioned on earlier categories.")
    generation_where: list[WherePredicate] = Field(default_factory=list, description="Extra surface-quality predicates applied only during Designer example generation, not runtime matching.")
    generation_where_examples: list[str] = Field(default_factory=list, description="Invented, semantically valid reader examples excluded by generation preferences. Include all declared context. Lint replays examples and checks admitted facts.")
    consumes: list[str] = Field(default_factory=list, description="Numeric/counted slots claimed by this rule so value-accounting knows their numbers were used.")
    satisfies: dict[str, list[str]] = Field(default_factory=dict, description="Obligations structurally discharged by this construction ({slot: [need, ...]}).")
    bindings: dict[str, dict[str, str]] = Field(default_factory=dict, description="Explicit grammatical role links between matched slots ({source_slot: {need: target_slot}}).")
    event_roles: dict[str, dict[Literal["actor", "recipient", "comparison-actor", "comparison-recipient"], str]] = Field(
        default_factory=dict, description="Participant slots per predicate occurrence, including embedded comparisons.")
    group_subjects: list[str] = Field(default_factory=list, description="Distinct named subjects of a shared, individually applicable copular property.")
    local_binders: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Quantified variable and any pronouns bound only within this construction.",
    )
    references: dict[str, str] = Field(default_factory=dict, description="Explicit anaphoric reference links binding a referring slot to its antecedent slot ({source: target}).")
    disambiguates: list[str] = Field(default_factory=list, description="Category-gated single-unit slots whose sense (and sub-sense) this construction explicitly commits when matched.")
    independent_clause: bool = Field(default=False, description="Marks a complete fact-emitting sentence rule usable by clause-boundary validation.")
    requires_contrast_host: bool = Field(default=False, description="Keep a contrastive continuation attached to its governing clause even when it can stand alone.")
    comparison_where: list[WherePredicate] = Field(default_factory=list, description="Additional predicates required only for the relation following an independently stated quantity.")
    complete_comparison: bool = Field(default=False, description="Require the comparison clause to cover its predicate and any restrictions on its operands.")
    emits: list[FactEmit] = Field(default_factory=list, description="Typed facts emitted into the FactStore when this rule matches.")
    overrides: dict[str, str] | None = Field(default=None, description="Explicit overlap override declaring why this rule intentionally supersedes another ({rule: id, reason: ...}).")

    @model_validator(mode="after")
    def _satisfaction_contract_is_explicit(self) -> "PatternRule":
        for sequence in self.match.values():
            if sequence and not isinstance(sequence[0], list):
                head = True
                for index, token in enumerate(sequence):
                    if token.context_role and not head:
                        raise ValueError("context_role slots must precede the dependent clause")
                    if token.lookahead and (head or index != len(sequence) - 1):
                        raise ValueError("lookahead must follow a nonempty match and end the rule")
                    head = head and bool(token.context_role)
                if head:
                    raise ValueError("context_role needs a dependent clause")
            elif any(t.context_role or t.lookahead for part in sequence for t in part):
                raise ValueError("clause context and boundaries require a single sentence")
        if self.requires_contrast_host and not self.independent_clause:
            raise ValueError('requires_contrast_host applies only to independent clauses')
        if self.independent_clause and (self.phase != 'read' or 'sentence' not in self.match or not self.emits):
            raise ValueError('independent_clause requires a fact-emitting read-phase sentence rule')
        if self.comparison_where and (not self.complete_comparison
                                      or [e.fact for e in self.emits] != ["quantity", "relation"]):
            raise ValueError("comparison_where requires a complete comparison after a stated quantity")
        if self.complete_comparison and (
            self.phase != "read" or "sentence" not in self.match
            or not any(e.fact == "relation" for e in self.emits)
        ):
            raise ValueError("complete_comparison requires a read-phase sentence emitting a relation")
        _validate_sense_selection(self.disambiguates, declared_match_tokens(self.match))
        declared = declared_match_tokens(self.match)
        open_actors = {name: t.open_actor_of for name, t in declared.items() if t.open_actor_of}
        if open_actors:
            if (self.phase != "read" or self.references or len(self.emits) != 1
                    or any(declared[name].type != "entity" or not declared[name].referential
                           or not declared[name].common_noun_cat or predicate not in declared
                           for name, predicate in open_actors.items())):
                raise ValueError("open_actor_of requires typed participants and their predicates")
            effect = self.emits[0]
            if effect.fact == "measured_content_change":
                name, predicate = next(iter(open_actors.items()))
                if (len(open_actors) != 1 or not declared[predicate].finite_form
                        or any(re.search(rf"\b{re.escape(name)}\b", str(v)) for v in effect.fields.values())):
                    raise ValueError("open actor cannot supply a measured effect field")
            elif effect.fact == "batch_evidence" and effect.fields.get("kind") == "recipient-relation":
                required = {role: (name, verb) for verb, row in self.event_roles.items()
                            for role, name in row.items()}
                if (not {"actor", "comparison-actor", "comparison-recipient", "recipient"} <= required.keys()
                        or open_actors != dict(required[role] for role in ("actor", "comparison-actor"))
                        or len(open_actors) != 2 or not effect.attribution
                        or effect.attribution.actor != required["actor"][0]
                        or effect.attribution.predicate != required["actor"][1]
                        or any(effect.fields.get(field) != "{" + required[role][0] + "}"
                               for field, role in (("entity", "actor"), ("container", "recipient"),
                                                   ("acquisition", "comparison-recipient")))
                        or not any(set(p.same_lemma or ()) == open_actors.keys() for p in self.where)):
                    raise ValueError("open transfer requires both comparison roles and actor agreement")
            else:
                raise ValueError("open_actor_of requires an independent effect or a conditional comparison")
        for predicate, participants in self.event_roles.items():
            if (predicate not in declared or not participants
                    or not (declared[predicate].finite_form or declared[predicate].past_participle)
                    or any(name not in declared or declared[name].type not in {"name", "entity", "proper_name"}
                           for name in participants.values())):
                raise ValueError("event_roles requires predicate and participant slots from the same construction")
        for token in declared.values():
            if token.generation_name_tail:
                splits = [p.text_prefix_split for p in self.where if p.text_prefix_split
                          and p.text_prefix_split.text == token.slot]
                if (len(splits) != 1 or splits[0].prefix_attr != "owner"
                        or splits[0].prefix not in declared or not declared[splits[0].prefix].possessed):
                    raise ValueError("generation_name_tail requires a matching text_prefix_split with a possessed owner")
            spec = token.generation_enumeration
            if spec and spec.count_slot:
                count = declared.get(spec.count_slot)
                if count is None or not (count.counted or count.type in {"counted", "number"}):
                    raise ValueError("enumeration count_slot must identify a counted slot")
        for emission in self.emits:
            roles = emission.attribution
            if roles is None:
                continue
            if roles.elapsed_time and (roles.elapsed_time not in declared or not declared[roles.elapsed_time].elapsed_time):
                raise ValueError("timing attribution requires a declared elapsed_time span")
            if roles.elapsed_anchors and not roles.elapsed_time:
                raise ValueError("elapsed_anchors require timing attribution")
            if self.phase != "read" or "sentence" not in self.match or emission.options_from:
                raise ValueError("attribution requires a sentence event emission")
            slots = (roles.predicate, roles.actor, roles.recipient, roles.transfer_source, roles.subject,
                     roles.reason_tail, roles.reason_actor,
                     roles.reason_predicate, *(roles.reason or ()), *roles.reason_entities,
                     roles.period, roles.recipient_count, *(roles.site or ()), *(roles.observation or ()))
            if roles.observation and (roles.site or emission.fact != "quantity" or emission.each):
                raise ValueError("a local observation requires a single quantity without a separate site")
            if roles.recipient_count and not roles.recipient:
                raise ValueError("a counted recipient needs a recipient role")
            if roles.transfer_source and (not roles.recipient or roles.actor != roles.recipient):
                raise ValueError("an explicit transfer source requires a recipient acting as the subject")
            if any(name is not None and (name not in declared or declared[name].span) for name in slots):
                raise ValueError("attribution must name declared single-unit slots")
            if (roles.reason_tail or roles.reason_actor or roles.reason_predicate or roles.reason_entities) and not roles.reason:
                raise ValueError("attribution reason roles need a reason span")
        if self.disambiguates and (self.phase != 'read' or 'sentence' not in self.match):
            raise ValueError('sense selection requires a read-phase sentence rule')
        if self.references and (self.phase != "read" or "sentence" not in self.match):
            raise ValueError("reference bindings require a read-phase sentence rule")
        for source, target in self.references.items():
            if not source or not target or source == target or target in self.references:
                raise ValueError("reference bindings need distinct, direct target slots")
            if "refers" in self.satisfies.get(source, []):
                raise ValueError("reference binding cannot also satisfy refers with a sentinel")
        if self.generation_where_examples and not self.generation_where:
            raise ValueError("generation_where_examples requires generation_where")
        if context := self.generation_context:
            if question := context.question:
                if self.question_assumption != "retained":
                    raise ValueError("a governing question requires a retained introduction")
                if any(slot not in declared or not declared[slot].cat for slot in question.identities.values()):
                    raise ValueError("governing question identities need typed target slots")
            if host := context.host:
                borrowed = {k for k, t in declared.items() if t.context_role}
                host_slots = declared_match_tokens({"sentence": host.sentence})
                linked = {v for k, v in context.target_surface_links.items() if k in host_slots}
                if not borrowed <= linked:
                    raise ValueError("every borrowed role needs a host surface link")
                if host.relation == "antecedent" and not any(
                        t.context_role == "antecedent" for t in declared.values()):
                    raise ValueError("an antecedent host requires a reference slot")
                if host.object_slot and host.object_slot not in declared:
                    raise ValueError("unknown attachment object slot")
                if any(slot not in declared or not (declared[slot].counted or declared[slot].type == "counted")
                       for slot in host.shared_member_units):
                    raise ValueError("shared list units must name counted target slots")
                if host.rule_id == self.id:
                    raise ValueError("a generation host requires a distinct rule")
                if host.relation == "preceding_verb" and not any(
                        pred.preceding_verb_category for pred in self.where):
                    raise ValueError("a generation host requires a preceding verb gate")
                if host.relation in {"clause", "list"}:
                    sentence = self.match.get("sentence")
                    if not sentence or not isinstance(sentence[0], MatchToken):
                        raise ValueError("a hosted clause requires a flat sentence")
                    first = sentence[0]
                    if host.relation == "clause" and not (first.lit or first.cat and first.slot):
                        raise ValueError("a dependent clause needs an explicit linker")
                    if host.relation == "list" and not (first.lit and first.consume_skipped
                                                        and all(not s.isalnum() for s in first.lit_options)):
                        raise ValueError("a list entry must start with a consumed delimiter")
            support = declared_match_tokens({i: item.sentence for i, item in enumerate(
                [*context.before, *context.after, *([context.host] if context.host else [])])})
            for name, target in context.target_owner_links.items():
                if name not in support or target not in declared or not declared[target].possessed:
                    raise ValueError("target_owner_links needs a context slot and a possessed target")
            for name, target in context.target_surface_links.items():
                if name not in support or target not in declared:
                    raise ValueError("target_surface_links needs declared context and target slots")
        if self.generation == "contextual" and self.generation_context is None:
            raise ValueError("a contextual rule needs `generation_context`")
        if self.generation_context and (
            self.generation_context.target_integral_share_links or self.generation_context.whole_partition
            or self.generation_context.preserve_qualifiers
        ):
            context = self.generation_context
            supports = declared_match_tokens({
                i: s.sentence for i, s in enumerate([*context.before, *context.after])
            })
            for name in context.preserve_qualifiers:
                target = context.target_identity_links.get(name)
                if (name not in supports or target not in declared
                        or not supports[name].qualified or not declared[target].qualified):
                    raise ValueError("preserve_qualifiers needs an identity link between qualified noun slots")
            if context.whole_partition:
                whole, *shares = context.whole_partition
                slots = {**supports, **declared}
                if (whole not in supports or not supports[whole].counted
                        or any(s not in slots or slots[s].type != "fraction" for s in shares)):
                    raise ValueError("whole_partition needs a counted context and two fractional stages")
            for whole, share in context.target_integral_share_links.items():
                if (whole not in supports or not supports[whole].counted
                        or share not in declared or declared[share].type not in {"fraction", "ratio", "multiplier"}):
                    raise ValueError("integral share links need a counted context and a target fraction")
        if self.generation != "contextual" and self.generation_context is not None:
            raise ValueError(
                "`generation_context` requires `generation: contextual`"
            )
        if (self.question_consumers or self.question_role != "condition") and self.question_assumption is not True:
            raise ValueError("explicit question attachments require question_assumption: true")
        if self.question_assumption and (
            self.phase != "read" or "sentence" not in self.match
        ):
            raise ValueError(
                f"rule {self.id!r}: question_assumption requires a read-phase "
                "sentence rule"
            )
        if self.question_assumption == "retained":
            first = self.match["sentence"][0]
            if not (first.at_start and isinstance(first.lit, str) and len(first.lit.split()) == 1):
                raise ValueError("a retained introduction needs one anchored initial literal")
        for slot, needs in self.satisfies.items():
            if not slot or not needs:
                raise ValueError(
                    f"rule {self.id!r}: pattern satisfaction needs a slot "
                    "and at least one obligation"
                )
            if len(needs) != len(set(needs)) or any(not need for need in needs):
                raise ValueError(
                    f"rule {self.id!r}: pattern satisfaction obligations "
                    "must be non-empty and unique"
                )
        return self


class AskInterpretation(StrictModel):
    """One explicit semantic reading of an ambiguous ask surface."""

    id: str = Field(description="Unique identifier for this candidate interpretation within the ask.")
    label: str = Field(description="Short user-facing label shown in the clarification prompt.")
    description: str = Field(default="", description="Longer explanation of what this reading computes.")
    kind: str = Field(description="Semantic reading kind tag distinguishing this interpretation.")
    # Most query fields are one templated scalar. Exact coordinated-holder
    # asks preserve their explicitly named members as a templated list so a
    # consumer never has to recover scope by enumerating every fact holder.
    resolves: dict[str, str | list[str]] = Field(description="Query dictionary (with consumer and templated slot fields) executed if this reading is chosen.")


class AskEvidenceRule(StrictModel):
    """One ordinary premise rule required by an answerable ask scenario.

    ``bindings`` maps a premise-rule slot to a normalized query field. The
    generator still realizes the premise through that rule and the ordinary
    document solver remains the only proof that the resulting set suffices.
    """

    rule: str = Field(description="ID of the premise rule used to realize supporting evidence.")
    identities: dict[str, str] = Field(default_factory=dict, description="Constrain premise slot identities without fixing their numeric values.")
    for_each: str | None = Field(default=None, description="Repeat this evidence step for each member of a resolved query list, binding its value as $member.")
    bindings: dict[str, str] = Field(default_factory=dict, description="Map {premise_slot: normalized_query_field} linking generated evidence to the ask.")
    surfaces: dict[str, str] = Field(default_factory=dict, description="Constrain declared premise slots to existing forms in this evidence context.")


class AskValidatedSlotBinding(StrictModel):
    """Map one generated ask slot to typed fields on reviewed facts.

    A counted slot needs both its lexical identity and numeric value. Keeping
    those field names in pack data lets, for example, a duration span align
    with a reviewed rate denominator without teaching the authoring runtime a
    specific consumer or sentence shape.
    """

    identity_field: str = Field(min_length=1, description="Fact field name supplying the lexical identity for this ask slot.")
    value_field: str | None = Field(default=None, min_length=1, description="Optional fact field name supplying the numeric value for a counted ask slot.")


class PropertyParameterSlot(StrictModel):
    """Link an ask slot to a property formula parameter."""

    slot: str = Field(description="Ask slot name supplying the parameter value.")
    component: Literal["identity", "qualifier"] = Field(default="identity", description="Which component of the slot ('identity' or 'qualifier') binds the parameter.")


class PropertyGenerationDef(StrictModel):
    """Bind ask generation slots to declared category/word property formulas."""

    subject: str = Field(description="Ask slot naming the entity or category bearing the property.")
    property: str = Field(description="Ask slot or literal naming the queried property.")
    parameters: list[PropertyParameterSlot] = Field(description="Ordered parameter slot bindings for the property formula.")


class EvidencePlan(StrictModel):
    """A sufficient proof shape for an independently realizable question.

    Each step binds premise slots to question slots or to plan-local variables.
    The latter are shared by steps but never projected into the question.
    """

    interpretation: str | None = Field(default=None, description="Explicit reading required to use this evidence plan.")
    question: dict[str, str] = Field(default_factory=dict)
    steps: list[AskEvidenceRule] = Field(min_length=1, max_length=3)


class ScenarioStep(StrictModel):
    """Bind an ordinary premise pattern or a structural fold production."""

    rule: str | None = None
    slots: dict[str, str] = Field(default_factory=dict)
    fold: list[str] = Field(default_factory=list, max_length=32)
    facts: list[str] = Field(default_factory=list, max_length=8)
    continuation: bool = False
    attachment: Literal["leading", "trailing", "relative"] | None = None
    subject_forms: dict[Literal["standalone", "leading", "trailing", "relative"], str] = Field(
        default_factory=dict, description="Alternative positions and subject surfaces for one complete measurement step.")
    requires: list[str] = Field(default_factory=list, max_length=8, description="Required emitted kinds from this occurrence.")
    review_fields: dict[str, tuple[str, str]] = Field(
        default_factory=dict, description="Join reviewed steps by role and (emitted kind, field).")
    review_alternatives: list[str] = Field(default_factory=list, max_length=12)
    include: list[str] = Field(default_factory=list, max_length=12)

    @property
    def review_sources(self):
        return (self.rule, *self.review_alternatives) if self.review_fields else ()

    @model_validator(mode="after")
    def _one_source(self) -> "ScenarioStep":
        if self.review_alternatives and (not self.review_fields or
                len(self.review_sources) != len(set(self.review_sources))):
            raise ValueError("review alternatives need distinct sources and a shared field contract")
        if self.rule:
            if self.fold or self.facts:
                raise ValueError("a scenario premise has a single evidence source")
        elif not self.fold or not self.facts or self.slots or self.continuation or self.requires or self.include:
            raise ValueError("a fold production needs tokens and observed fact kinds")
        return self


class QuestionSurface(StrictModel):
    """Correlated slot choices for one grammatical question, without evidence."""

    terminal: Literal[".", "?"] | None = None
    names: list[str] = Field(default_factory=list, max_length=8)
    domains: dict[str, list[str | int]] = Field(default_factory=dict)
    variants: list[list[dict[str, str]]] = Field(default_factory=list)
    question: dict[str, str]
    include: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _surface(self) -> "QuestionSurface":
        surfaces = [*self.question.values(),
                    *(str(v) for domain in self.domains.values() for v in domain),
                    *(v for group in self.variants for option in group for v in option.values())]
        self._check_phrases(surfaces)
        variables = [*self.names, *self.domains]
        for choices in self.variants:
            if not choices or not choices[0] or any(v.keys() != choices[0].keys() for v in choices):
                raise ValueError("every variant must bind the same roles")
            variables.extend(choices[0])
        if (len(set(variables)) != len(variables) or any(not k.isidentifier() for k in variables)
                or any(not values for values in self.domains.values())):
            raise ValueError("scenario variables require unique names and nonempty domains")
        return self

    @staticmethod
    def _check_phrases(surfaces):
        if any(not s.strip() or len(s.split()) > 6 or any(c in s for c in "?!\n") or s.endswith(".")
               for s in surfaces):
            raise ValueError("scenario slots must be nonempty phrases")


class ScenarioPlan(QuestionSurface):
    """A question production linked to its required sources or operands."""

    self_contained: bool = False
    surface: bool = Field(default=False, description="Reuse the correlated question slots for independent specimens.")
    # A cross-pack production is available only with the named premise pack.
    requires_pack: str | None = Field(default=None, min_length=1)
    # Possessed question slot -> (zero-based premise step, participant slot).
    owner_links: dict[str, tuple[int, str]] = Field(default_factory=dict)
    review_bindings: dict[str, tuple[str, Literal["mention", "singular", "plural", "next_weekday"]]] = Field(
        default_factory=dict, description="Question variable to reviewed role and realization.")
    review_pronouns: dict[str, list[str]] = Field(
        default_factory=dict, description="Correlated pronominal forms for a reviewed mention.")
    steps: list[ScenarioStep] = Field(default_factory=list, max_length=6)
    operands: list[str] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def _bounded(self) -> "ScenarioPlan":
        if any(step.review_fields for step in self.steps) and any(
                not step.review_fields or not step.rule or step.continuation or step.attachment
                for step in self.steps):
            raise ValueError("review joins require independently replayable named steps with field bindings")
        if self.requires_pack and not any(
            step.rule and step.rule.startswith(self.requires_pack + "/") for step in self.steps
        ):
            raise ValueError("a scenario pack dependency must supply a premise step")
        if sum(map(bool, (self.steps, self.operands, self.self_contained))) != 1:
            raise ValueError("choose generated premises or question-local operands or a self-contained ask")
        positions = [step.attachment for step in self.steps if step.attachment]
        if any(s.subject_forms for s in self.steps) and (
            len(self.steps) != 1 or not self.steps[0].rule or self.steps[0].review_fields
            or positions or self.steps[0].continuation
        ):
            raise ValueError("subject forms require one independent named premise")
        if (positions != sorted(set(positions)) or {"relative", "trailing"} <= set(positions) or any(
                not step.rule or step.continuation for step in self.steps if step.attachment)
                or any(not step.attachment for step in self.steps[len(self.steps) - len(positions):])):
            raise ValueError("attach at most one leading and one trailing complete rule after story steps")
        if self.steps and self.steps[0].continuation:
            raise ValueError("a continuation needs a preceding production")
        # Only a single document can license a scenario. Never splice
        # arbitrary prose or completed questions into a token production.
        self._check_phrases(v for step in self.steps
                            for v in (*step.slots.values(), *step.subject_forms.values()))
        for production in (self.operands, *(step.fold for step in self.steps)):
            if production and (not any("@" in token for token in production)
                               or any(len(token.split()) != 1 or token[-1] in ".?!" for token in production)):
                raise ValueError("a token production must contain separate tokens and a variable")
        variables = {*self.names, *self.domains, *(key for group in self.variants for key in group[0])}
        roles = {key for step in self.steps for key in step.review_fields}
        if any(name not in variables or role not in roles
               for name, (role, _) in self.review_bindings.items()):
            raise ValueError("review bindings need a scenario variable and a declared evidence role")
        for name, pronouns in self.review_pronouns.items():
            if (name not in self.review_bindings or self.review_bindings[name][1] != "mention"
                    or not pronouns or not any(set(pronouns) <= group[0].keys() for group in self.variants)):
                raise ValueError("review pronouns require a mention and one correlated set of forms")
        return self


class AskGenerationDef(StrictModel):
    """Declarative constraints that apply only to ask realization."""

    scenario: ScenarioPlan | None = None
    standalone: QuestionSurface | None = None
    recognition_only: bool = Field(default=False, description="The standalone surface can only decline. An evidence-bearing reading belongs to another rule.")
    context_required: bool = Field(default=False, description="Whether this ask requires generated premise context to be valid.")
    context_strategy: Literal["evidence", "conditional"] | None = Field(default=None, description="How context is combined: 'evidence' (preceding sentences) or 'conditional' ('If ..., <question>').")
    evidence_plans: list[EvidencePlan] = Field(default_factory=list, description="Alternative aligned premise sequences for standalone questions. A $ variable links premise roles.")
    evidence_rules: list[AskEvidenceRule] = Field(default_factory=list, description="Premise rules used to realize minimal answerable evidence for this ask.")
    slot_sources: dict[
        str, Literal["reference_group", "reference_year"]
    ] = Field(default_factory=dict, description="Bind ask slots to compiled project reference tables instead of open lexical fillers.")
    slot_categories: dict[str, str | list[str]] = Field(default_factory=dict, description="Restrict generation fillers for an ask slot to specific category/categories without narrowing runtime matching.")
    where: list[WherePredicate] = Field(default_factory=list, description="Generation-only cross-slot constraints applied when realizing ask examples.")
    validated_slot_bindings: dict[str, AskValidatedSlotBinding] = Field(default_factory=dict, description="Map ask slots to normalized fact fields on validated premise reviews.")
    validated_source_bindings: dict[str, str] = Field(default_factory=dict, description="Preserve an exact surface bound by a reviewed premise rule slot when pairing with this ask.")
    omit_slots: list[str] = Field(default_factory=list, description="Optional capture-only ask slots that generation must never realize.")
    prefer_omit_slots: list[str] = Field(default_factory=list, description="Optional ask slots omitted by default during generation unless explicitly requested.")
    requires_committed_answer: bool = Field(default=False, description="Require answerable ask generation to produce a committed solver answer.")
    property_bindings: PropertyGenerationDef | None = Field(default=None, description="Bind ask slots to declared category/word property formulas for generation.")

    @model_validator(mode="after")
    def _context_strategy_is_explicit(self) -> "AskGenerationDef":
        if self.standalone and (self.context_required or self.scenario and self.scenario.surface):
            raise ValueError("a standalone surface needs an independent question with one production")
        if self.scenario and (self.recognition_only or self.evidence_rules or self.evidence_plans
                              or self.context_strategy == "conditional"):
            raise ValueError("a constructive scenario must own its evidence plan")
        if self.evidence_plans and (self.context_required or self.evidence_rules):
            raise ValueError("standalone evidence plans cannot require embedding context")
        if self.context_required != (self.context_strategy is not None):
            raise ValueError(
                "context_required and context_strategy must be declared together"
            )
        if self.recognition_only and (self.evidence_rules or self.evidence_plans or self.requires_committed_answer):
            raise ValueError("a recognition-only ask cannot declare answer generation")
        for step in self.evidence_rules:
            if bool(step.for_each) != ("$member" in step.bindings.values()):
                raise ValueError("repeated evidence requires a collection and a $member binding")
        if any(step.for_each or step.identities for plan in self.evidence_plans for step in plan.steps):
            raise ValueError("repeated evidence requires a resolved question query")
        if self.context_strategy is not None and not (
            self.evidence_rules or self.scenario and any(step.rule and not step.attachment for step in self.scenario.steps)
        ):
            raise ValueError(
                "a generated context strategy requires at least one evidence rule"
            )
        return self


class QuestionEvidenceDef(StrictModel):
    """A dependent constituent bound by the host grammar, never a story assertion."""

    kind: str = Field(min_length=1)
    role: Literal["event", "policy", "state", "goal", "input"]
    status: Literal["hypothetical", "presupposed", "intended", "specified"]
    anchors: list[str] = Field(default_factory=list)
    borrow: list[str] = Field(default_factory=list)
    links: dict[str, str] = Field(default_factory=dict, description="Pronouns controlled by a borrowed role of the host ask.")
    population_links: dict[str, tuple[str, str]] = Field(default_factory=dict, description="Plural role to (population evidence kind, borrowed member role).")
    connector_slot: str | None = None
    initial_connector: bool = False
    fields: list[str] = Field(default_factory=list)
    when_bound: str | None = None
    connector: str | None = None
    through_end: bool = False
    dimensions: bool = False


class AskForm(StrictModel):
    """An independently matched question pattern with a shared resolution."""

    question: list[MatchToken] = Field(min_length=1, description="Ordered MatchToken sequence for this alternate question surface.")
    where: list[WherePredicate] = Field(default_factory=list, description="Cross-slot predicates enforced on this alternate question surface.")
    satisfies: dict[str, list[str]] = Field(default_factory=dict, description="Obligations structurally discharged by this alternate question surface ({slot: [need, ...]}).")
    disambiguates: list[str] = Field(default_factory=list, description="Category-gated single-unit slots whose sense/sub-sense this alternate form commits.")
    generation: AskGenerationDef | None = Field(default=None, description="Optional form-specific ask generation constraints.")
    prefer_for_generation: bool = Field(default=False, description="Prefer this alternate surface over the default question form during ask generation.")


class AskRule(StrictModel):
    """One declarative question pattern mapping a question surface to an answer consumer query."""

    id: str = Field(description="Unique namespaced ask identifier (e.g., ask/how-many-combined).")
    match: dict[Literal["question"], list[MatchToken]] = Field(description="Ordered sequence of MatchTokens matched against the question sentence.")
    where: list[WherePredicate] = Field(default_factory=list, description="Cross-slot structural, agreement, and lexical compatibility predicates for this question.")
    satisfies: dict[str, list[str]] = Field(default_factory=dict, description="Obligations structurally discharged by this question construction ({slot: [need, ...]}).")
    disambiguates: list[str] = Field(default_factory=list, description="Category-gated single-unit slots whose sense/sub-sense this ask explicitly commits.")
    resolves: dict[str, str | list[str]] = Field(default_factory=dict, description="Query dictionary dispatched to answer.py (must include consumer and any templated slot fields).")
    clarification: str | None = Field(default=None, description="Clarification prompt shown when interpretations lists multiple semantic readings.")
    interpretations: list[AskInterpretation] = Field(default_factory=list, description="Explicit alternative readings for a genuinely ambiguous ask surface (mutually exclusive with resolves).")
    generation: AskGenerationDef = Field(default_factory=AskGenerationDef, description="Declarative constraints guiding ask scenario generation and evidence pairing.")
    alternate_forms: dict[str, AskForm] = Field(default_factory=dict, description="Named alternate question surfaces sharing this ask's resolves/interpretations contract.")
    local_evidence: list[QuestionEvidenceDef] = Field(default_factory=list, max_length=6)
    question_subject: str | None = Field(default=None, description="Nominal slot introducing the subject of an attached premise.")
    _question_form: str = PrivateAttr(default="default")

    @property
    def question_form(self) -> str:
        return self._question_form

    def question_forms(self) -> tuple["AskRule", ...]:
        forms = [self]
        for name, spec in self.alternate_forms.items():
            form = AskRule(
                id=self.id, match={"question": spec.question}, where=spec.where,
                satisfies=spec.satisfies, disambiguates=spec.disambiguates,
                local_evidence=self.local_evidence, question_subject=self.question_subject, resolves=self.resolves, clarification=self.clarification,
                interpretations=self.interpretations, generation=spec.generation or self.generation,
            )
            form._question_form = name
            forms.append(form)
        return tuple(forms)

    @model_validator(mode="after")
    def _anchor_is_first(self) -> "AskRule":
        """`at_start` on any token but the first can never match.

        Token N>0 anchored to the start would need tokens 0..N-1 to match BEFORE
        the start, so the ask silently matches nothing — a dead rule that a dev
        gate reports as a clean 0 SOLVED. Fail at load instead: an anchor that
        cannot fire is an authoring mistake, and prose does not enforce.
        """
        owned = set()
        slots = declared_match_tokens(self.match)
        open_actors = [(name, t) for name, t in slots.items() if t.open_actor_of]
        if open_actors:
            name, subject = open_actors[0]
            predicate = slots.get(subject.open_actor_of)
            if (len(open_actors) != 1 or subject.type != "entity" or not subject.referential
                    or not subject.common_noun_cat or not predicate or predicate.cat != "change_receipt_verb"
                    or not predicate.bare_form or self.resolves != {"consumer": "change", "entity": "{" + name + "}"}
                    or self.local_evidence or self.interpretations):
                raise ValueError("open_actor_of on a question requires a change receipt by the payer")
        if self.question_subject is not None:
            subject = slots.get(self.question_subject)
            if subject is None or not subject.cat or subject.span:
                raise ValueError("question_subject requires one category-gated nominal slot")
        for clause in self.local_evidence:
            names = [*clause.anchors, *clause.borrow, *clause.links, *clause.population_links,
                     *(v for v in (clause.when_bound, clause.connector_slot) if v)]
            if (set(clause.population_links).intersection([*clause.links, *clause.borrow])
                    or any(not kind or member not in clause.borrow
                           for kind, member in clause.population_links.values())):
                raise ValueError(f"{self.id}: a population link needs a distinct borrowed member")
            if (not set(clause.links.values()).issubset(clause.borrow)
                    or set(clause.links).intersection(clause.borrow)):
                raise ValueError(f"{self.id}: a local link needs a distinct borrowed antecedent")
            if (sum(bool(x) for x in (clause.connector_slot, clause.initial_connector, clause.connector)) > 1
                    or (clause.role == "input") != (clause.status == "specified")
                    or clause.role == "goal" and clause.status != "intended"):
                raise ValueError(f"{self.id}: incompatible evidence status or connector")
            if (not self.resolves or not set(names).issubset(slots)
                    or (clause.dimensions and (clause.role != "input" or clause.anchors
                                               or "quantity" not in self.resolves))
                    or (not clause.dimensions and not clause.anchors)):
                raise ValueError(f"{self.id}: invalid local evidence anchors {names} in {list(slots)}")
            for name in clause.fields:
                if name not in self.resolves or name == "consumer" or name in owned:
                    raise ValueError(f"{self.id}: invalid or multiply owned local evidence field {name}")
                owned.add(name)
        for seq in self.match.values():
            for i, tok in enumerate(seq):
                if tok.lookahead or tok.context_role:
                    raise ValueError("clause context and boundaries are premise-reader tokens")
                if tok.at_start and i != 0:
                    raise ValueError(
                        f"ask {self.id!r}: `at_start` is only meaningful on the "
                        f"FIRST token of a match sequence (found at index {i})"
                    )
        has_resolution = bool(self.resolves)
        has_interpretations = bool(self.interpretations)
        if has_resolution == has_interpretations:
            raise ValueError(
                f"ask {self.id!r}: define exactly one of `resolves` or "
                "`interpretations`"
            )
        if self.interpretations:
            if not self.clarification:
                raise ValueError(
                    f"ask {self.id!r}: ambiguous asks require `clarification`"
                )
            ids = [choice.id for choice in self.interpretations]
            if len(ids) != len(set(ids)):
                raise ValueError(
                    f"ask {self.id!r}: interpretation ids must be unique"
                )
        choices = {choice.id for choice in self.interpretations}
        for plan in self.generation.evidence_plans:
            if plan.interpretation not in (choices or {None}):
                raise ValueError(f"ask {self.id!r}: evidence plan must match a declared interpretation")
        declared_tokens = declared_match_tokens(self.match)
        declared_slots = set(declared_tokens)
        _validate_sense_selection(self.disambiguates, declared_tokens)
        if any(not name or name == "default" for name in self.alternate_forms):
            raise ValueError(f"ask {self.id!r}: alternate form names must be non-empty and cannot be 'default'")
        if self.alternate_forms:
            self.question_forms()  # Apply the ordinary question validation to every form.
        for predicate in self.generation.where:
            slots = predicate.number_compatible or predicate.same_lemma or predicate.distinct
            if category := predicate.bound_requires_category:
                slots = [category.bound, category.slot]
            if frame := predicate.verb_roles_compatible:
                slots = [frame.verb, *(slot for roles in frame.roles.values() for slot in roles)]
            if not slots:
                raise ValueError(f"ask {self.id!r}: unsupported predicate in generation.where")
            if set(slots) - declared_slots:
                raise ValueError(f"ask {self.id!r}: generation.where names unknown slots")
        for slot, needs in self.satisfies.items():
            if slot not in declared_slots:
                raise ValueError(
                    f"ask {self.id!r}: pattern satisfaction names unknown "
                    f"slot {slot!r}"
                )
            if not needs or len(needs) != len(set(needs)) or any(
                not need for need in needs
            ):
                raise ValueError(
                    f"ask {self.id!r}: pattern satisfaction obligations "
                    "must be non-empty and unique"
                )
        if self.generation.property_bindings is not None:
            binding = self.generation.property_bindings
            names = [binding.subject, binding.property, *(p.slot for p in binding.parameters)]
            if len(names) != len(set(names)) or set(names) - declared_slots:
                raise ValueError("property generation bindings need distinct declared slots")
        unknown_generation_slots = (
            set(self.generation.slot_sources)
            | set(self.generation.slot_categories)
            | set(self.generation.validated_slot_bindings)
            | set(self.generation.validated_source_bindings)
            | set(self.generation.omit_slots)
            | set(self.generation.prefer_omit_slots)
        ) - declared_slots
        if unknown_generation_slots:
            raise ValueError(
                f"ask {self.id!r}: generation constraints name unknown slots: "
                + ", ".join(sorted(unknown_generation_slots))
            )
        if len(self.generation.omit_slots) != len(
            set(self.generation.omit_slots)
        ):
            raise ValueError(
                f"ask {self.id!r}: generation omit_slots repeats a slot"
            )
        preferred = set(self.generation.prefer_omit_slots)
        if len(preferred) != len(self.generation.prefer_omit_slots):
            raise ValueError(f"ask {self.id!r}: generation prefer_omit_slots repeats a slot")
        if any(token.slot in preferred for token in self.match.get("question", [])):
            raise ValueError(f"ask {self.id!r}: generation prefer_omit_slots requires optional slots")
        if preferred.intersection(self.generation.omit_slots):
            raise ValueError(f"ask {self.id!r}: generation omit_slots already omits a preferred slot")
        locked_generation_slots = (
            set(self.generation.slot_sources)
            | set(self.generation.slot_categories)
            | set(self.generation.validated_slot_bindings)
            | set(self.generation.validated_source_bindings)
        ) & set(self.generation.omit_slots)
        if locked_generation_slots:
            raise ValueError(
                f"ask {self.id!r}: omitted generation slots also have "
                "generation sources/categories/validated bindings: "
                + ", ".join(sorted(locked_generation_slots))
            )
        if any(
            not source_slot
            for source_slot in self.generation.validated_source_bindings.values()
        ):
            raise ValueError(
                f"ask {self.id!r}: validated source bindings need a "
                "non-empty premise slot"
            )
        for slot, categories in self.generation.slot_categories.items():
            declared = categories if isinstance(categories, list) else [categories]
            if not declared or any(not category for category in declared):
                raise ValueError(
                    f"ask {self.id!r}: generation slot {slot!r} needs at "
                    "least one non-empty category"
                )
            if len(declared) != len(set(declared)):
                raise ValueError(
                    f"ask {self.id!r}: generation slot {slot!r} repeats a category"
                )
        return self


_IMPORT_ALIAS_RE = re.compile(r"^[a-z][a-z0-9_-]*$")


class RuleTemplate(StrictModel):
    """Data-only defaults and a premise or ask body with parameters."""

    kind: Literal["premise", "ask"] | None = Field(
        default=None,
        description="Target rule kind ('premise' or 'ask'). Required on shared rulekit/templates@1 library templates.",
    )
    description: str | None = Field(
        default=None,
        description="Optional author-facing summary of the reusable construction.",
    )
    parameters: dict[str, object] = Field(default_factory=dict, description="Default parameter values referenced inside rule via {parameter: name}.")
    parameter_choices: dict[str, list[object]] = Field(
        default_factory=dict, description="Optional closed sets of literal values, including the default, for individual parameters.",
    )
    rule: dict[str, object] = Field(description="Parameterized PatternRule or AskRule body expanded by variants.")

    @model_validator(mode="after")
    def _validate_choices(self):
        from .rule_templates import _exact_eq, _reject_nested_references

        for key, values in self.parameter_choices.items():
            if key not in self.parameters:
                raise ValueError(f"choices for unknown template parameter {key!r}")
            _reject_nested_references(values)
            if not any(_exact_eq(self.parameters[key], v) for v in values):
                raise ValueError(f"choices for {key!r} must include its default")
        return self


class TemplatesDoc(StrictModel):
    """Reusable rule-template library imported by rulekit/rules@1 documents."""

    format: Literal["rulekit/templates@1"] = Field(description="Document format discriminator for shared rule-template library files.")
    templates: dict[str, RuleTemplate] = Field(min_length=1, description="Named reusable premise or ask templates exported by this library.")

    @model_validator(mode="after")
    def _validate_library_templates(self) -> "TemplatesDoc":
        from .rule_templates import validate_template_definition

        for name, tmpl in self.templates.items():
            if tmpl.kind is None:
                raise ValueError(
                    f"shared template {name!r} in rulekit/templates@1 must declare kind ('premise' or 'ask')"
                )
            validate_template_definition(name, tmpl)
        return self


class TemplateVariant(StrictModel):
    """A stable public identity instantiated from a local or imported template."""

    id: str = Field(description="Unique public rule or ask identifier for this template instantiation.")
    template: str = Field(description="Local template name or imported 'alias/name' reference.")
    arguments: dict[str, object] = Field(default_factory=dict, description="Parameter overrides passed into the referenced template.")


class AskVariant(TemplateVariant):
    """A scenario belongs to this exact question form, independent of shared defaults."""

    scenario: ScenarioPlan | None = None
    generation: AskGenerationDef | None = None


class RuleVariant(TemplateVariant):
    """Premise variants may also override their author-facing description."""

    description: str | None = Field(default=None, description="Optional variant-specific description overriding the template's description.")


class RulesDoc(StrictModel):
    """Pack rules document declaring premise rules, ask rules, templates, and variants."""

    format: Literal["rulekit/rules@1"] = Field(description="Document format discriminator for pack rules files.")
    template_imports: dict[str, str] = Field(
        default_factory=dict,
        description="Named aliases importing shared rulekit/templates@1 libraries (e.g. frames: templates/frames.yaml or arith: arithmetic:templates/frames.yaml).",
    )
    rules: list[PatternRule] = Field(default_factory=list, description="Premise pattern rules matching statements and emitting facts.")
    asks: list[AskRule] = Field(default_factory=list, description="Ask rules matching questions and resolving to answer consumers.")
    templates: dict[str, RuleTemplate] = Field(default_factory=dict, description="Local parameterized rule templates expanded by variants and ask_variants.")
    variants: list[RuleVariant] = Field(default_factory=list, description="Premise rule instances expanded from local or imported templates.")
    ask_variants: list[AskVariant] = Field(default_factory=list, description="Ask rule instances expanded from local or imported templates.")
    _expanded_variants: list[PatternRule] = PrivateAttr(default_factory=list)
    _expanded_ask_variants: list[AskRule] = PrivateAttr(default_factory=list)

    @model_validator(mode="after")
    def _expand_variants(self, info: ValidationInfo):
        from .rule_templates import expand_rule_template, validate_template_name

        for tname in self.templates:
            validate_template_name(tname)
        for alias, target in self.template_imports.items():
            if not _IMPORT_ALIAS_RE.match(alias):
                raise ValueError(
                    f"invalid template_imports alias {alias!r} (must match [a-z][a-z0-9_-]*)"
                )
            if not target or not target.strip():
                raise ValueError(f"template_imports alias {alias!r} must name a template file")

        ctx = info.context or {}
        imported_templates: dict[str, RuleTemplate] = ctx.get("imported_templates") or {}
        used_aliases: set[str] = set()

        ids: set[str] = set()
        for rule in [*self.rules, *self.asks]:
            if rule.id in ids:
                raise ValueError(f"rule id {rule.id!r} defined twice")
            ids.add(rule.id)

        def resolve_template(variant: TemplateVariant, expected_kind: Literal["premise", "ask"]) -> RuleTemplate:
            ref = variant.template
            if "/" in ref:
                alias, _, tname = ref.partition("/")
                if not alias or not tname or "/" in tname:
                    raise ValueError(
                        f"rule {variant.id!r}: invalid imported template reference {ref!r} (expected 'alias/name')"
                    )
                if alias not in self.template_imports:
                    raise ValueError(
                        f"rule {variant.id!r}: unknown template_imports alias {alias!r} in {ref!r}"
                    )
                tmpl = imported_templates.get(ref)
                if tmpl is None:
                    raise ValueError(
                        f"rule {variant.id!r}: template {tname!r} not found in imported library {self.template_imports[alias]!r}"
                    )
                used_aliases.add(alias)
            else:
                if ref not in self.templates:
                    raise ValueError(f"rule {variant.id!r}: unknown template {ref!r}")
                tmpl = self.templates[ref]
            if tmpl.kind is not None and tmpl.kind != expected_kind:
                raise ValueError(
                    f"rule {variant.id!r}: template {ref!r} has kind {tmpl.kind!r}, cannot be used in "
                    f"{'ask_variants' if expected_kind == 'ask' else 'variants'}"
                )
            return tmpl

        def expand(variants, model, expected_kind: Literal["premise", "ask"]):
            expanded = []
            for variant in variants:
                tmpl = resolve_template(variant, expected_kind)
                if variant.id in ids:
                    raise ValueError(f"rule id {variant.id!r} defined twice")
                try:
                    # The loader can reuse expansion for this exact YAML document.
                    # Always run the typed validators, including on cache hits.
                    expansions = ctx.get("expanded_rules")
                    if expansions is not None and variant.id in expansions:
                        raw = expansions[variant.id]
                    else:
                        raw, _ = expand_rule_template(tmpl, variant)
                        if expansions is not None:
                            expansions[variant.id] = raw
                    if isinstance(variant, AskVariant) and variant.generation:
                        if variant.scenario:
                            raise ValueError("declare the variant scenario once, under generation")
                        raw = {**raw, "generation": {**raw.get("generation", {}),
                                                    **variant.generation.model_dump(exclude_unset=True)}}
                    if isinstance(variant, AskVariant) and variant.scenario:
                        raw = {**raw, "generation": {**raw.get("generation", {}), "scenario": variant.scenario}}
                    expanded.append(model.model_validate(raw))
                except ValueError as error:
                    raise ValueError(
                        f"rule {variant.id!r} from template {variant.template!r}: {error}"
                    ) from error
                ids.add(variant.id)
            return expanded

        self._expanded_variants = expand(self.variants, PatternRule, "premise")
        self._expanded_ask_variants = expand(self.ask_variants, AskRule, "ask")
        unused_aliases = sorted(set(self.template_imports) - used_aliases)
        if unused_aliases:
            raise ValueError(f"unused template_imports alias(es): {unused_aliases}")
        return self

    @property
    def compiled_rules(self) -> list[PatternRule]:
        return [*self.rules, *self._expanded_variants]

    @property
    def compiled_asks(self) -> list[AskRule]:
        return [*self.asks, *self._expanded_ask_variants]


# ---------------------------------------------------------------------------
# synth rules
# ---------------------------------------------------------------------------


class FactShape(StrictModel):
    """Pattern or emission template for one fact inside a synthesizer rule."""

    fact: str = Field(description="Fact kind matched in when/unless or emitted in emit.")
    model_config = ConfigDict(extra="allow")  # field -> variable or literal

    def bindings(self) -> dict[str, object]:
        return dict(self.model_extra or {})


class SynthRule(StrictModel):
    """Declarative forward-chaining synthesizer deriving new facts from existing facts."""

    id: str = Field(description="Unique namespaced synthesizer rule identifier.")
    when: list[FactShape] = Field(description="Fact patterns that must all unify in the FactStore for this synthesizer to fire.")
    unless: list[FactShape] = Field(default_factory=list, description="Negative fact patterns blocking this synthesizer when present.")
    emit: list[FactShape] = Field(description="Derived facts added to the FactStore using bound variables/expressions.")


class SynthDoc(StrictModel):
    """Pack synthesizer document declaring forward-chaining fact derivation rules."""

    format: Literal["rulekit/synth@1"] = Field(description="Document format discriminator for pack synthesizer files.")
    rules: list[SynthRule] = Field(description="Forward-chaining synthesizer rules run to fixpoint after reading.")


# ---------------------------------------------------------------------------
# question requirements
# ---------------------------------------------------------------------------


class RequirementShape(StrictModel):
    """Question requirement shape declaring what evidence a question needs."""

    id: str = Field(description="Unique identifier for this question requirement shape.")
    match: dict[str, list[MatchToken]] = Field(description="MatchToken sequence recognizing the question surface.")
    needs: list[dict[str, str]] = Field(description="Required evidence slots/facts expected for an answerable question.")
    supplied_when: dict[str, dict[str, str]] | None = Field(default=None, description="Conditions under which a required fact is considered already supplied.")


class RequirementsDoc(StrictModel):
    """Pack question-requirements document."""

    format: Literal["rulekit/requirements@1"] = Field(description="Document format discriminator for pack requirements files.")
    shapes: list[RequirementShape] = Field(description="Question requirement shapes.")


# ---------------------------------------------------------------------------
# guards / pack / project
# ---------------------------------------------------------------------------


class ConversionDef(StrictModel):
    """Linear unit conversion factor (1 `from` = `factor` `to`)."""

    from_: str = Field(alias="from", description="Source unit lemma (e.g., week, kilogram, meter).")
    to: str = Field(description="Target unit lemma (e.g., day, gram, centimeter).")
    factor: float = Field(description="Multiplicative factor converting one source unit into target units.")
    # A cross-dimension factor may be valid only for one substance. Water's
    # mass/volume relation, for example, must never make kilograms globally
    # interchangeable with litres. The registry stores these rows separately
    # and only a consumer carrying the matching substance may traverse them.
    substance: str | None = Field(default=None, description="Optional substance restricting a cross-dimension conversion (e.g., water).")
    # Some conventional period factors are valid for projecting a cadence but
    # not for exact elapsed-time comparison (a year is treated as 52 weeks in
    # elementary word problems, while calendar duration is not exactly 364
    # days). Scoped pairs keep that assumption out of general unit folding.
    scope: Literal["general", "cadence"] = Field(default="general", description="Conversion scope: 'general' everywhere or 'cadence' only for recurring-rate projection.")

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class ConversionsDoc(StrictModel):
    """Pack unit-conversions document."""

    format: Literal["rulekit/conversions@1"] = Field(description="Document format discriminator for pack conversions files.")
    conversions: list[ConversionDef] = Field(description="Declared pairwise unit conversions.")


class AffineScaleDef(StrictModel):
    """Affine scale conversion: to_value = (from_value + offset) * factor."""

    # to_value = (from_value + offset) * factor
    from_: str = Field(alias="from", description="Source scale unit lemma (e.g., celsius).")
    to: str = Field(description="Target scale unit lemma (e.g., fahrenheit).")
    offset: float = Field(description="Additive offset applied before multiplying by factor.")
    factor: float = Field(description="Multiplicative scale factor applied after offset.")

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class AffineConversionsDoc(StrictModel):
    """Conversions between scales with a ZERO POINT of their own.

    `rulekit/conversions@1` holds a FACTOR only, which is right for units that
    share an origin (a kilometre is a thousand metres from the same zero) and
    wrong for temperature: Celsius and Fahrenheit disagree about where zero is,
    so no factor can relate them. The form here is affine:

        to_value = (from_value + offset) * factor

    A SEPARATE table, deliberately, for the same reason `rulekit/calendar@1` is
    separate: `conversions@1` is read PAIRWISE by the word-problem
    convertible-unit fold in every arithmetic corpus, and teaching that fold
    about offsets would change unit folding everywhere to serve two questions.
    Nothing but the `affine-convert` consumer reads this.
    """

    format: Literal["rulekit/affine-conversions@1"] = Field(description="Document format discriminator for affine scale conversion files.")
    scales: list[AffineScaleDef] = Field(description="Declared affine scale conversions (read only by affine-convert).")


class ContractionsDoc(StrictModel):
    """Clitic -> the word it stands for, applied at tokenization.

    A word-specific fact, so it is pack data (constitution rule 1) rather than
    the dict it used to be in `kernel/tokenize.py`. The morphology helpers next
    to it there (`_naive_singular`, `_ORDINAL`) derive a form from a SHAPE and
    are legitimately structural; this derives one WORD from another, and only a
    table can say which.
    """

    format: Literal["rulekit/contractions@1"] = Field(description="Document format discriminator for pack contractions files.")
    expansions: dict[str, str] = Field(description="Lower-case clitic suffix mapped to its expanded full word.")

    @model_validator(mode="after")
    def _clitics_are_suffixes(self) -> "ContractionsDoc":
        for clitic in self.expansions:
            if not clitic:
                raise ValueError("a contraction clitic must not be empty")
            if clitic != clitic.lower():
                # matching is done on a lower-cased surface, so an upper-case
                # key would sit in the table matching nothing
                raise ValueError(f"contraction clitic {clitic!r} must be lower-case")
        return self


class ElementsDoc(StrictModel):
    """Standard atomic weights, element symbol -> g/mol.

    An atomic mass keyed on a SYMBOL is a word-specific fact, so it is pack
    data and no element is ever named in a consumer.

    The table doubles as the VALIDATOR for the formula reader: a token is read
    as a chemical formula only when EVERY symbol in it is a key here. Without
    that, an acronym-shaped word would parse as a compound — 'FBI' is F+B+I and
    all three are real symbols, which is exactly why the reader ALSO requires a
    digit and why the formula slot only appears in a chemistry ask.
    """

    format: Literal["rulekit/elements@1"] = Field(description="Document format discriminator for chemical atomic-weight files.")
    materials: dict[str, str] = Field(default_factory=dict, description="Exact chemical formulas for unambiguous material names.")
    phases: dict[str, str] = Field(default_factory=dict)
    masses: dict[str, float] = Field(description="Element symbol (e.g., H, O, Fe) mapped to standard atomic weight in g/mol.")

    @model_validator(mode="after")
    def _symbols_are_well_formed(self) -> "ElementsDoc":
        # A symbol is one capital plus an optional lowercase — the shape the
        # tokenizer and the reader both assume. A malformed key would sit in
        # the table matching nothing, which is the dead-rule failure mode this
        # repo fails loudly on rather than tolerating.
        import re
        for sym in self.masses:
            if not re.fullmatch(r"[A-Z][a-z]?", sym):
                raise ValueError(
                    f"element symbol {sym!r} must be one capital plus an "
                    "optional lowercase letter"
                )
        return self


class CalendarDoc(StrictModel):
    """How many DAYS make one unit of each calendar span.

    A divisor keyed on a UNIT WORD is a word-specific fact, so it lives in a
    pack rather than in the `calendar` consumer (constitution rule 1).

    Deliberately NOT `rulekit/conversions@1`, though the shape is similar: that
    table is read PAIRWISE by the word-problem convertible-unit fold, so a
    'month -> day' row there would silently rewrite "$5 per month" in every
    arithmetic corpus. A separate table keeps the blast radius at this one
    consumer. 'month' and 'year' are averages (365.25/12 and the Julian year) --
    a calendar month has no fixed length, and a whole-unit span is what this
    family asks for.
    """

    format: Literal["rulekit/calendar@1"] = Field(description="Document format discriminator for pack calendar tables.")
    span_units: dict[str, float] = Field(description="Calendar unit lemma mapped to its length in days (used only by the calendar consumer).")
    # month NAME (and abbreviation) -> its number. Word-specific facts,
    # so they live here and not in the consumer -- the same reason as
    # the span divisors above. English-only by construction: a pack for
    # another language ships its own table and the consumer is unchanged.
    months: dict[str, int] = Field(default_factory=dict, description="Month name or abbreviation mapped to its 1-based month number (1–12).")


class QuantityFormulaDef(StrictModel):
    """Physical quantity formula evaluated over dimension-bound operands."""

    # a named physical quantity -> an expression over DIMENSION names, e.g.
    # quantity=speed expr="distance / time". Sibling of FormulaDef below: that
    # one keys on (shape, quantity) because a geometry formula needs the shape to
    # disambiguate; a physical quantity names its formula on its own.
    quantity: str = Field(description="Target physical quantity lemma (e.g., speed, force).")
    expr: str = Field(description="Arithmetic formula over declared dimension names (e.g., 'distance / time').")
    reference_surface: str | None = Field(
        default=None, min_length=1,
        description="Surface lemma licensed by the formula's physical constants.",
    )
    # Where unit-bearing operands may be read. Question-only is the safe,
    # backward-compatible default; document scope is an explicit trade in
    # which the physics consumer owns every accounted premise value too.
    scope: Literal["question", "document"] = Field(default="question", description="Where unit-bearing operands may be read: 'question' only (default) or full 'document'.")


class PhysicalUnit(StrictModel):
    dimension: str
    symbols: list[str] = Field(min_length=1)
    names: list[str] = Field(default_factory=list)
    scale: str = "1"
    power: int = Field(default=1, ge=1, le=3)
    affine_to: str | None = None


class PhysicalRelation(StrictModel):
    equation: str
    variables: dict[str, str]
    constants: dict[str, str]
    units: dict[str, str]
    phase: str | None = None
    domains: dict[str, Literal["positive", "nonnegative", "real"]] = Field(default_factory=dict)


class FormulasDoc(StrictModel):
    """A quantity->formula table plus the unit->dimension map that binds it.

    The dimensions map is what makes operand binding ORDER-INDEPENDENT, and that
    is the whole point of it. The alternative — filling the formula's parameters
    from the question's numbers positionally — reads difg's phrasing correctly
    and is WRONG on English: "an object that took 5 seconds to travel 100 meters"
    would answer 0.05 m/s with total confidence. Binding each number by the
    DIMENSION of its own unit cannot be fooled by word order.

    ONE canonical unit per dimension, on purpose. Listing both 'kilogram' and
    'gram' under `mass` would silently scale-mix: "the weight of a 300 g object"
    would answer 2940 N instead of 2.94. An unlisted unit binds nothing and the
    formula declines (a NameError in `evaluate`), which is the honest outcome —
    precision before coverage.
    """

    format: Literal["rulekit/formulas@1"] = Field(description="Document format discriminator for physics formulas files.")
    dimensions: dict[str, list[str]] = Field(description="Dimension name mapped to its single canonical unit lemma (e.g., mass: [kilogram]).")
    formulas: list[QuantityFormulaDef] = Field(description="Declared physical quantity formulas.")
    physical_units: dict[str, PhysicalUnit] = Field(default_factory=dict)
    relations: dict[str, PhysicalRelation] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _one_unit_per_dimension(self) -> "FormulasDoc":
        # The docstring's "ONE canonical unit per dimension" is ENFORCED here,
        # because prose does not enforce: a second unit is a second SCALE, and
        # the consumer multiplies whatever it binds ("the weight of a 300 g
        # object" -> 2940 N instead of 2.94). A list is still the shape because
        # the field reads as a set of units, but exactly one is admissible.
        #
        # Surface VARIANTS are not a reason to widen this — the map is keyed on
        # LEMMAS, and canonicalising 'metres'/'meters' -> 'meter' is the
        # lexicon's job (its `plural:` field), not this table's.
        for dim, units in self.dimensions.items():
            if len(units) != 1:
                raise ValueError(
                    f"dimension {dim!r} must list exactly one canonical unit "
                    f"(got {units!r}) — a second unit is a second scale"
                )
        return self


class FormulaDef(StrictModel):
    """Geometry formula keyed by (shape, quantity)."""

    # a geometry formula: (shape, quantity) -> an expression over named dimensions
    # and the constant `pi`, e.g. shape=circle quantity=area expr="pi * radius**2".
    # DECLARATIVE DATA, never a Python branch (constitution: formulas ->
    # synthesizers with category gates). The `geometry` consumer binds the named
    # dimensions from the ask and evaluates expr.
    shape: str = Field(description="Geometric shape lemma (e.g., circle, rectangle, triangle).")
    quantity: str = Field(description="Target geometric measure lemma (e.g., area, perimeter, hypotenuse).")
    expr: str = Field(description="Arithmetic expression over named dimensions and pi.")


class CalculationChoice(StrictModel):
    prerequisites: dict[str, list[str]] = Field(default_factory=dict)
    actions: list[str]
    missing: str
    prompt: str
    label: str
    description: str
    value: str | None = None
    borrow: str | None = None

    @model_validator(mode="after")
    def check_origin(self):
        if self.prerequisites.keys() - set(self.actions):
            raise ValueError("Unknown clarification action")
        if bool(self.value) == bool(self.borrow):
            raise ValueError("a clarification needs one value or a bound unit")
        return self


class CalculationConvention(StrictModel):
    id: str
    description: str


class OperandRelation(StrictModel):
    """A comparison of two indexed, asserted operand roles before solving."""

    relation: Literal["less", "at_most", "different", "same", "subset"]
    left: str
    right: str


class MathematicalProperty(StrictModel):
    """A sampler constraint on the actual mathematical operand."""

    kind: Literal["polynomial", "removable_limit", "elementary_series", "parametric_linear"]
    degrees: list[Annotated[int, Field(ge=0, le=12)]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _degrees(self):
        if self.degrees and self.kind != "polynomial":
            raise ValueError("Only a polynomial property takes degrees")
        return self


class NotationPlan(StrictModel):
    """Slot assignments select a production. Sentences and answers are never fixtures."""

    model_config = ConfigDict(coerce_numbers_to_str=True)
    question: dict[str, str]
    expected_operation: str | None = None
    math_property: MathematicalProperty | None = None
    select: list[str] = Field(default_factory=list)
    steps: list[dict[str, dict[str, str]]] = Field(default_factory=list)
    relations: list[OperandRelation] = Field(default_factory=list)
    # Alternative sampled operand templates for the same reviewed question.
    contrasts: dict[str, dict[str, str]] = Field(default_factory=dict)
    local: dict[str, dict[str, str]] | list[dict[str, dict[str, str]]] | None = None
    missing: int | None = Field(default=None, ge=0)
    clarification: bool = False


class ParticipantForms(StrictModel):
    subject: str
    possessive: str


class NotationDoc(StrictModel):
    """Finite productions for typed calculation operands and their owners."""

    format: Literal["rulekit/notation@1"]
    article_omissions: dict[Literal["description", "definite"], list[str]] = Field(default_factory=dict)
    participants: dict[Literal["speaker", "speaker_group", "addressee"], ParticipantForms] = Field(
        default_factory=dict
    )
    skeleton: dict[Literal["article", "copula", "interrogative", "auxiliary",
                           "connector", "pronoun", "particle", "quantifier", "negator"], list[str]] = Field(default_factory=dict)
    term_categories: dict[str, str | list[str]] = Field(default_factory=dict)
    preferred_gates: dict[str, str] = Field(default_factory=dict)
    coordinations: list[list[str]] = Field(default_factory=list)
    ordinal_endings: dict[str, str] = Field(default_factory=dict)
    number_terms: dict[str, Literal["cardinal", "multiplier"]] = Field(default_factory=dict)
    operation_terms: dict[str, list[str]] = Field(default_factory=dict)
    letter_terms: list[str] = Field(default_factory=list)
    structural_terms: list[str] = Field(default_factory=list)
    unit_symbols: dict[str, dict[str, str]] = Field(default_factory=dict)
    operation_fields: dict[str, list[str]] = Field(default_factory=dict)
    spelling: dict[str, str] = Field(default_factory=dict)
    domains: dict[str, list[str | int | float]] = Field(default_factory=dict)
    generation: dict[str, list[NotationPlan]] = Field(default_factory=dict)
    terms: dict[str, dict[str, str]] = Field(default_factory=dict)
    fragments: dict[str, list[str]] = Field(default_factory=dict)
    sources: dict[str, list[str] | list[list[str]]] = Field(default_factory=dict)
    antecedents: dict[str, str] = Field(default_factory=dict)
    shapes: dict[str, list[str]] = Field(default_factory=dict)
    clarifications: dict[str, CalculationChoice] = Field(default_factory=dict)
    conventions: dict[Literal["unit", "surface"], dict[str, CalculationConvention]] = Field(default_factory=dict)


class GeometryDoc(StrictModel):
    """Pack geometry-formulas document."""

    format: Literal["rulekit/geometry@1"] = Field(description="Document format discriminator for pack geometry files.")
    formulas: list[FormulaDef] = Field(description="Declared (shape, quantity) geometry formulas.")


class QuarantineEntry(StrictModel):
    """Documentation entry for a quarantined (deliberately withheld) word."""

    tags: list[str] = Field(default_factory=list, description="Classification tags describing why this word is quarantined.")
    reason: str = Field(description="Explanation of why this word is withheld from the active lexicon.")


class QuarantineDoc(StrictModel):
    """Withheld surfaces checked against explicit entries and declared plurals."""

    format: Literal["rulekit/quarantine@1"] = Field(description="Document format discriminator for pack quarantine files.")
    words: dict[str, QuarantineEntry] = Field(description="Withheld words mapped to their quarantine tags and rationale.")


class GuardSetting(StrictModel):
    """Enable/disable setting and optional parameters for one runtime safety guard."""

    enabled: bool = Field(default=True, description="Whether this safety guard is active during reading/answering.")
    model_config = ConfigDict(extra="allow")


class GuardsDoc(StrictModel):
    """Pack safety-guards configuration document."""

    format: Literal["rulekit/guards@1"] = Field(description="Document format discriminator for pack guards files.")
    guards: dict[str, GuardSetting] = Field(description="Guard name mapped to its enabled flag and parameters.")


class PackDoc(StrictModel):
    """Pack manifest declaring metadata and dependencies."""

    format: Literal["rulekit/pack@1"] = Field(description="Document format discriminator for pack manifests.")
    name: str = Field(description="Unique pack name referenced by project.yaml and other packs' requires lists.")
    version: str = Field(default="0.1.0", description="Pack version string.")
    requires: list[str] = Field(default_factory=list, description="Names of packs that must load before this pack.")
    activation: dict[str, object] = Field(default_factory=lambda: {"always": True}, description="Pack activation condition (default: always active).")
    description: str | None = Field(default=None, description="Human-readable summary of what this pack provides.")


class DatasetDef(StrictModel):
    parquet: str
    question: str = "question"
    answer: str = "answer"
    # TYPED GOLD (docs/corpora.md). Absent (the default) => today's
    # float path, byte-identical: the loader parses "#### <n>" to a bare float and
    # skips any row it cannot. `typed` => the loader classifies the gold payload
    # STRUCTURALLY into a harness.firewall.TypedGold, so a gold like "68.04 kg",
    # "$215.14" or "50%" becomes scorable instead of being dropped at build time.
    # GSM8K does NOT set this, so no GSM8K item can construct a TypedGold and no
    # GSM8K item can take the typed branch — byte-identity is a property of the
    # SHAPE of the change, not a lucky outcome.
    gold: Literal["typed"] | None = None
    # HOLDOUT GROUPING. Absent (the default) => the dev-train/dev-holdout cut
    # buckets on the item's own text, byte-identical to before this field
    # existed. Set to a parquet column name => items sharing that column's value
    # land on the SAME side of the internal cut. FOLIO needs this because its
    # items share premise blocks (340 stories -> 1,001 items): a per-item hash
    # puts one story's conclusions on both sides, so dev-holdout stops being a
    # tuning-overfit proxy — the story was already visible from dev-train.
    # Item IDENTITY (item_id) stays on the question text regardless.
    group: str | None = None


class SplitDef(StrictModel):
    from_: str = Field(alias="from")
    bucket: Literal["md5-even", "md5-odd"] | None = None
    firewall: Literal["aggregate-only"] | None = None

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class ProjectionSplitDef(StrictModel):
    """One sentence→semantic-graph corpus slice.

    Projection corpora are deliberately separate from ``DatasetDef``: their
    gold is a logical form, not an answer payload, so routing them through the
    numeric/typed answer judge would erase the intermediate representation the
    corpus exists to measure.
    """

    parquet: str
    text: str = "text"
    logical_form: str = "logical_form"
    item_id: str = "id"
    case: str = "case"
    scored: str | None = "scored"
    firewall: Literal["inspectable", "aggregate-only"] = "inspectable"


class ProjectionProjectDef(StrictModel):
    adapter: Literal["cogs", "pmb"]
    legacy_bridge: bool = True
    splits: dict[str, ProjectionSplitDef]

    @model_validator(mode="after")
    def _required_slices(self) -> "ProjectionProjectDef":
        if self.adapter == "cogs":
            required = {
                "dev-train",
                "dev-holdout",
                "calibration",
                "test",
                "generalization",
            }
            protected = {"test", "generalization"}
        else:
            required = {"train", "development", "test"}
            protected = {"test"}
        missing = required - set(self.splits)
        if missing:
            raise ValueError(
                f"projection project is missing required slices: {sorted(missing)}"
            )
        for name in protected:
            if self.splits[name].firewall != "aggregate-only":
                raise ValueError(
                    f"projection split {name!r} must be aggregate-only"
                )
        return self


class RecurrenceScope(StrictModel, frozen=True):
    """Evidence and selection for a default applied to a recurring activity."""

    actor: str = Field(min_length=1)
    activity: str = Field(min_length=1)
    item: str = Field(min_length=1)
    items_per_period: int = Field(ge=0)
    period: str = Field(min_length=1)
    duration: float = Field(gt=0, allow_inf_nan=False)
    duration_unit: str = Field(min_length=1)
    activity_periods: int = Field(gt=0)
    basis: Literal["per-period", "explicit-span", "activity-total"]
    selected_periods: int = Field(gt=0)
    target: str = Field(min_length=1)
    unit: str = Field(min_length=1)

    @model_validator(mode="after")
    def _complete_selection(self) -> "RecurrenceScope":
        if self.selected_periods != (1 if self.basis == "per-period" else self.activity_periods):
            raise ValueError("selected periods must agree with the recurrence basis")
        return self


class PurchaseExpense(StrictModel, frozen=True):
    sentence: int
    actor: str
    item: str
    value: float
    currency: str
    # None denotes another participant's separate expense.
    deduction: float | None


class PurchaseScope(StrictModel, frozen=True):
    """One question's cash interval and measured quote, in the quote currency."""

    actor: str
    item: str
    site: str | None = None
    movement: str
    basis: Literal["past", "narrative-present", "prior-preparation"]
    purpose_sentence: int
    quote_sentence: int
    opening_sentence: int
    closing_sentence: int
    opening: float
    closing: float
    currency: str
    price: float
    unit: str
    expenses: tuple[PurchaseExpense, ...] = ()
    allocation_sentence: int | None = None


class AssumptionSource(StrictModel, frozen=True):
    """One source occurrence in the local interpretation, with its own coordinates."""

    sentence: int
    source: str
    kind: str
    position: int | None = None
    participant: str | None = None
    recipient: str | None = None
    action: str | None = None
    details: tuple[str, ...] = ()
    item: str | None = None
    measure: str | None = None
    amount: float | None = None
    period: str | None = None
    site: str | None = None
    conditional: bool = False


class InferenceScope(StrictModel, frozen=True):
    ask: str
    question: int
    activity: str
    sources: tuple[AssumptionSource, ...]


AssumptionScope = RecurrenceScope | PurchaseScope | InferenceScope


class DevGoldApproval(StrictModel):
    """A reviewed numeric disagreement, scoped to one project's training slice."""

    dataset: str = Field(min_length=1)
    slice: Literal["dev-train"]
    item_id: str = Field(pattern=r"^\S+$")
    published: float = Field(strict=True, allow_inf_nan=False)
    accepted: float = Field(strict=True, allow_inf_nan=False)
    assumptions: list[str] = Field(default_factory=list)
    assumption_scopes: dict[str, AssumptionScope] = Field(default_factory=dict)
    justification: str = Field(pattern=r"\S")
    approved_by: str = Field(pattern=r"\S")
    approved_on: date

    @model_validator(mode="after")
    def _distinct_answers(self) -> "DevGoldApproval":
        if self.published == self.accepted:
            raise ValueError("an approval needs two different answers")
        if len(set(self.assumptions)) != len(self.assumptions) or any(not a.strip() for a in self.assumptions):
            raise ValueError("assumption IDs must be distinct and nonempty")
        if self.assumption_scopes.keys() - set(self.assumptions):
            raise ValueError("each scope must refer to a reviewed assumption")
        return self


class ProjectDoc(StrictModel):
    format: Literal["rulekit/project@1"]
    name: str
    packs: list[str]
    assumption_reading: Literal["ordinary", "word-problem"] = Field(
        default="ordinary",
        description="Confirm defeasible projections or permit their disclosed use for word problems.",
    )
    purchase_reading: Literal["ordinary", "word-problem"] = Field(
        default="ordinary",
        description="Allow a disclosed attribution of the remaining cash decrease to one measured purchase.",
    )
    collection_reading: Literal["ordinary", "reported-inventory", "word-problem"] = Field(
        default="ordinary",
        description="Reported inventory permits a disclosed sum of contrasting classes. Word problems may also close a single restricted holding or share like acquisitions.",
    )
    retention_reading: Literal["ordinary", "word-problem"] = Field(
        default="ordinary",
        description="Opt in to a reported full-retention assumption for unqualified joint collection problems.",
    )
    bare_plural_reading: Literal["formal", "ordinary", "generic"] = Field(
        default="ordinary",
        description="Use strict laws, preserve ambiguity, or explicitly read unmarked classes as tendencies.",
    )
    datasets: dict[str, dict[str, DatasetDef]] = Field(default_factory=dict)
    approved_dev_discrepancies: list[DevGoldApproval] = Field(default_factory=list)
    splits: dict[str, SplitDef] = Field(default_factory=dict)
    projection: ProjectionProjectDef | None = None
    suite: str | list[str] | None = None  # one suite or an ordered composition

    @property
    def primary_dataset(self) -> str | None:
        return min(self.datasets, default=None)

    @model_validator(mode="after")
    def _validate_approvals(self) -> "ProjectDoc":
        seen = set()
        for entry in self.approved_dev_discrepancies:
            if "train" not in self.datasets.get(entry.dataset, {}):
                raise ValueError("approved discrepancies require a declared training dataset")
            key = (entry.dataset, entry.slice, entry.item_id)
            if key in seen:
                raise ValueError(f"duplicate DEV approval for {key}")
            seen.add(key)
        return self

    @model_validator(mode="after")
    def _one_evaluation_shape(self) -> "ProjectDoc":
        if self.projection is not None and (self.datasets or self.suite is not None):
            raise ValueError(
                "a projection project cannot also declare answer datasets or a suite"
            )
        return self


class ReferenceAttrDef(StrictModel):
    """One attribute of a reference table's rows.

    `by: year` marks a TIME-SERIES attribute: its row values are {year: number}
    maps and a lookup without a stated year DECLINES (answering "the population
    of France" with some silently-chosen year would be a confident guess — the
    engine's epistemics require the question to pin the series point).

    `group: true` marks a TEXT grouping column (e.g. continent): its values
    name the sets aggregates run over ("the total population of Europe") and
    are never themselves answerable — the engine has no text answer kind."""

    by: Literal["year"] | None = Field(default=None, description="Set 'year' for a time-series attribute whose values are {year: number} maps.")
    group: bool = Field(default=False, description="Marks a text grouping column (e.g., continent) usable as an aggregate filter.")

    @model_validator(mode="after")
    def _group_is_not_a_series(self) -> "ReferenceAttrDef":
        if self.group and self.by is not None:
            raise ValueError("a group column cannot also be a time series")
        return self


class ReferenceTableDef(StrictModel):
    """A table of curated real-world facts (difg's reference-seed pattern).

    Rows are plain mappings validated at REGISTRY COMPILE (not here) so the
    error can name the table, row and attribute. `key` names the row field the
    entity slot must match; every other row field must be a declared attribute."""

    name: str = Field(description="Reference table name queried by reference asks.")
    key: str = Field(description="Row field name matched against the entity slot.")
    attributes: dict[str, ReferenceAttrDef] = Field(description="Declared column schemas for every non-key row attribute.")
    rows: list[dict[str, object]] = Field(description="Curated data rows validated at registry compile time.")


class ReferenceDoc(StrictModel):
    """Curated reference data compiled into the FROZEN registry.

    The dict-not-DuckDB decision is deliberate for this tier: a point lookup
    against a frozen mapping is deterministic across processes by construction
    (the registry contract), and the data is hand-curated pack YAML exactly as
    conversions/formulas are. Tables that outgrow YAML arrive with the
    non-frozen resolver seam (plan phase B2), not by bloating this one."""

    format: Literal["rulekit/reference@1"] = Field(description="Document format discriminator for pack reference-table files.")
    tables: list[ReferenceTableDef] = Field(description="Curated reference tables compiled into the registry.")


KIND_MODELS: dict[str, type[BaseModel]] = {
    "rulekit/lexicon@1": LexiconDoc,
    "rulekit/categories@1": CategoriesDoc,
    "rulekit/conversions@1": ConversionsDoc,
    "rulekit/notation@1": NotationDoc,
    "rulekit/geometry@1": GeometryDoc,
    "rulekit/formulas@1": FormulasDoc,
    "rulekit/calendar@1": CalendarDoc,
    "rulekit/elements@1": ElementsDoc,
    "rulekit/contractions@1": ContractionsDoc,
    "rulekit/affine-conversions@1": AffineConversionsDoc,
    "rulekit/quarantine@1": QuarantineDoc,
    "rulekit/reference@1": ReferenceDoc,
    "rulekit/numbers@1": NumbersDoc,
    "rulekit/obligations@1": ObligationsDoc,
    "rulekit/rules@1": RulesDoc,
    "rulekit/templates@1": TemplatesDoc,
    "rulekit/synth@1": SynthDoc,
    "rulekit/requirements@1": RequirementsDoc,
    "rulekit/guards@1": GuardsDoc,
    "rulekit/pack@1": PackDoc,
    "rulekit/project@1": ProjectDoc,
}
