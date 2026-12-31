"""Measured container, totality transfer, and distributive container synthesizers."""

from __future__ import annotations


from ...data.registry import Registry
from ..evaluate import ArithmeticLog, evaluate
from ..facts import FactStore
from ..model import (
    BatchEvidence,
    BoundedActivityInquiry,
    ContainerContent,
    Fact,
    GroupTotal,
    MeasuredContentChange,
    Provenance,
    Quantity,
    TotalityEvent,
    TotalityTransfer,
)
from ..totals import _entity_total

_ACTIVE_MEASURED_CONTAINER = "$active:measured-container$"


def _measured_container_content_synth(
    store: FactStore, reg: Registry, log: ArithmeticLog
) -> list[Fact]:
    """Resolve elided measured updates into inspectable content events.

    The content amount is intentionally absent.  The source fact may state a
    resulting total or multiplier without stating that substance's own mass.
    An elided container resolves only when one prior aggregate anchor exists.
    """

    del reg, log
    changes = list(store.by_kind(MeasuredContentChange))
    anchors = [change for change in changes if change.operation == "set_total"]
    out: list[Fact] = []
    for change in changes:
        if change.occurrence is None:
            continue
        container = change.container
        if container == _ACTIVE_MEASURED_CONTAINER:
            prior = [
                anchor
                for anchor in anchors
                if anchor.occurrence is not None
                and anchor.occurrence < change.occurrence
            ]
            if len(prior) != 1:
                continue
            container = prior[0].container
        out.append(
            ContainerContent(
                provenance=Provenance(
                    source="synth/measured-container-content",
                    sentence=change.provenance.sentence,
                    assumption=change.provenance.assumption,
                ),
                container=container,
                content=change.content,
                operation=change.operation,
                occurrence=change.occurrence,
            )
        )
    return out

def _distributive_rate_source(q: Quantity) -> bool:
    """True when `q` genuinely STATES a per-container rate: the inherently
    distributive existential rule ('20 chairs IN EACH row'), or a plain
    fold whose subject carried a distributive determiner that learn.py
    tagged onto the provenance ('EACH box has 8 pens'). 'The second
    chapter is 36 pages' / 'bucket B has 30 seeds' fold to the identical
    (entity, measure) shape but state ONE instance's count — reading one
    as a rate is the garbage-total class this predicate exists to refuse.
    Shared by every rate-reading site (both container synths and the
    single-entity distributive-container branch) so the class has ONE
    definition, never a drifting mirror."""
    p = q.provenance
    if p.outside_event_frames:
        return False
    if p.source == "arithmetic/existential-premise-distributive":
        return True
    return p.distributive


def _container_count_source(q: Quantity, reg: Registry | None = None) -> bool:
    """Only directly stated counts can underlie a per-container product."""
    p = q.provenance
    if p.outside_event_frames:
        return False
    if p.source == "fold" or p.container_count:
        return True
    return (
        reg is not None
        and p.source == "arithmetic/stated-count-holding"
        and reg.word_in_category(q.measure, "quantity_container")
    )


def _container_contents_synth(store: FactStore, reg: Registry, log: ArithmeticLog) -> list[Fact]:
    """container-content bridge (mining candidate container-content-bridge):
    'Mia bought 3 boxes of pencils. Each box has 10 pencils.' folds to two
    ORDINARY Quantity facts the kernel already gets right today — a
    per-container RATE (CR: entity='box', measure='pencil', value=10, from
    "each box has...") and a holder's CONTAINER COUNT (H: entity='mia',
    measure='box', value=3, from "bought 3 boxes of pencils") — but nothing
    bridges them into 'mia has 30 pencils' because a Quantity's ENTITY being
    ANOTHER Quantity's MEASURE is a pure STRUCTURAL relation, not a lexical
    one: no ask shape or ordinary fold connects the two independently-true
    facts. This plugin closes exactly that gap by composition: whenever a
    Quantity CR's entity equals the container noun C and its measure is the
    content noun I, and a DIFFERENT Quantity H's measure is that same C,
    emit Quantity(entity=H.entity, measure=I, value=H.value*CR.value,
    verb=H.verb) — the holder's derived content total.

    Restricted to direct premise facts — never another synth plugin's own
    output. Holder counts are either historical raw folds or grammar-rule
    quantities whose provenance explicitly marks them `container_count`; a
    per-container rate may likewise be emitted by a rule whose provenance
    marks it distributive. This admits inline qualified package counts and an
    indefinite class statement such as "a large crate has 80 beads" without
    treating arbitrary rule-emitted quantities or a definite individual crate
    as package evidence.

    Decline-safe gates, all measured against dev-train (0 BROKE, 0 new
    wrong on the full 3772-item dev-train + dev-holdout diff):
    - exactly ONE container-rate CR for a given (C, I) pair — two rival
      per-container rates for the same container/content pair is
      ambiguous, never averaged or summed;
    - the holder must not itself BE the container ('the box has 10
      pencils. it has 3 pencils' can't bridge to itself);
    - the holder must not ALREADY hold a Quantity of measure I — a
      genuinely stated total is never overwritten or double-counted;
    - CR and H must share the same `time` (mixed-time arithmetic is
      unbuilt elsewhere in this kernel and stays unbuilt here).

    USE-GATED, not existence-gated (docs/composition.md): emitted at
    `sentence=-1`, exactly the SynthRule datalog
    convention (see `_apply_synth_rule` above) — never a real premise
    sentence index. The derived VALUE (H.value*CR.value) is a NEW number
    that was never itself stated in the text (unlike relation-to-quantity's
    derived values, which anchor a stated relation to an existing holding
    at the relation's own sentence); tagging it to a real sentence would
    let `guards._fact_values_by_sentence` treat that sentence's unrelated
    stated numbers as 'read' whenever they coincidentally equal the
    product (e.g. '3 boxes of pencils and 30 crayons' — 3*10=30 must never
    launder the untouched '30 crayons' as accounted for). `sentence=-1`
    never matches any premise or question `reading.sentence_index`, so the
    derived value simply never enters that accounting — exactly how Rate/
    Price/Goal/GroupTotal's OWN values stay use-gated today. The two
    STATED numbers this synth actually reads (H's own count, CR's own
    per-container rate) remain accounted the ordinary way, via their own
    untouched raw facts at their own real sentences — no guards.py change
    needed.

    Infrastructure only: this plugin's emitted fact currently has no
    consumer (no ask shape reads a container-content total yet) — it
    SOLVES 0 dev-train items on its own. Its payoff (container-content
    totality asks) is a separate, later increment, built on this branch."""
    out: list[Fact] = []
    direct_quantities = [
        q for q in store.by_kind(Quantity)
        if not q.provenance.source.startswith("synth/")
    ]
    # An unlicensed change also prevents using a stale count for this holder.
    uncertain = {(q.entity, q.measure, q.time) for q in direct_quantities
                 if q.provenance.outside_event_frames}
    holder_quantities = [
        q for q in direct_quantities if _container_count_source(q, reg)
        and (q.entity, q.measure, q.time) not in uncertain
    ]
    known_measures_by_entity: dict[str, set[str]] = {}
    for q in store.by_kind(Quantity):
        known_measures_by_entity.setdefault(q.entity, set()).add(q.measure)

    # a CR must genuinely STATE a per-container rate (`_distributive_rate_
    # source`, the distributive-container-total synth's own gate): 'The
    # second chapter is 36 pages' folds to the identical (entity, measure)
    # shape as 'Each box has 10 pencils' but states ONE instance's count —
    # composing it minted a garbage bridged total (book page = 2 × 36)
    # beside the genuinely stated one. Filtered BEFORE the uniqueness
    # check, so a specific instance's fact never blocks a real rate either.
    rates_by_pair: dict[tuple[str, str], list[Quantity]] = {}
    for q in direct_quantities:
        if not _distributive_rate_source(q):
            continue
        rates_by_pair.setdefault((q.entity, q.measure), []).append(q)

    contributions: dict[
        tuple[str, str, str, int | None, str | None, str | None, str | None, str | None],
        tuple[Quantity, str, float],
    ] = {}
    for (container, content), rates in rates_by_pair.items():
        if len(rates) != 1:
            continue  # ambiguous per-container rate — decline rather than guess
        (rate,) = rates
        for holder in holder_quantities:
            if holder.measure != container or holder.entity == container:
                continue
            if content in known_measures_by_entity.get(holder.entity, ()):
                continue  # never overwrite an already-known/stated total
            if holder.time != rate.time:
                continue  # mixed times — time arithmetic is unbuilt
            value = evaluate(
                f"{holder.value} * {rate.value}", {}, log,
                source="synth/container-contents",
            )
            key = (
                holder.entity,
                content,
                holder.verb,
                holder.occurrence,
                holder.time,
                holder.owner,
                holder.qualifier,
                holder.label,
                rate.measure_qualifier,
                rate.content_ref,
            )
            previous = contributions.get(key)
            if previous is not None:
                value = evaluate(
                    f"{previous[2]} + {value}", {}, log,
                    source="synth/container-contents-sum",
                )
            contributions[key] = (holder, content, value, rate.measure_qualifier, rate.content_ref)
            # mining candidate distributive-holder-enum: `rate` (CR) just
            # got composed into `holder`'s own bridged total above — its
            # (entity, measure) key is a per-unit RATE, not an independent
            # holding, so a downstream holder-enumeration consumer must not
            # sum it ALONGSIDE the bridged total it was consumed to derive
            # (see ArithmeticLog.consumed_rate_keys's own docstring).
            log.consumed_rate_keys.add((rate.entity, rate.measure))
    for holder, content, value, measure_qualifier, content_ref in contributions.values():
        out.append(
            Quantity(
                provenance=Provenance(
                    source="synth/container-contents",
                    sentence=-1,
                ),
                entity=holder.entity,
                measure=content,
                value=value,
                verb=holder.verb,
                occurrence=holder.occurrence,
                time=holder.time,
                owner=holder.owner,
                qualifier=holder.qualifier,
                measure_qualifier=measure_qualifier or None,
                content_ref=content_ref if measure_qualifier else None,
                label=holder.label,
            )
        )
    return out


def _container_totality_transfer_synth(
    store: FactStore,
    reg: Registry,
    log: ArithmeticLog,
) -> list[Fact]:
    """Move one source's unambiguous complete quantity into a container.

    A transfer can specify a package and its contents, or leave them
    anaphoric, as in "she puts them all in the bin". The
    transfer becomes quantitative only when the resolved source has exactly
    one non-container measure. Package counts are excluded because they name
    the means of carrying the contents, not additional contents to place in
    the destination. Multiple candidate content measures or multiple complete
    transfers from the same source decline rather than guessing.
    """
    out: list[Fact] = []
    transfers = list(store.by_kind(TotalityTransfer))
    for transfer in transfers:
        if sum(
            candidate.source == transfer.source
            for candidate in transfers
        ) != 1:
            continue

        if transfer.package is not None:
            # A source-wide total is usable only if every contribution
            # belongs to this lot, with a unique rate per package head.
            packages = [
                q for q in store.by_kind(Quantity)
                if q.entity == transfer.source and _container_count_source(q)
                and (q.provenance.container_count
                     or reg.word_in_category(q.measure.split("[", 1)[0], "quantity_container"))
            ]
            if not packages or any(
                q.measure.split("[", 1)[0] != transfer.package
                or q.provenance.sentence > transfer.provenance.sentence
                or q.value <= 0 or not float(q.value).is_integer()
                for q in packages
            ):
                continue
            if (transfer.package_quantifier
                    and reg.word_in_category(transfer.package_quantifier, "package_group_total_quantifier")
                    and sum(q.value for q in packages) != 2):
                continue

        measures = {
            quantity.measure.split("[", 1)[0]
            for quantity in store.by_kind(Quantity)
            if quantity.entity == transfer.source
            and not _distributive_rate_source(quantity)
            and (
                transfer.content is None
                or quantity.measure.split("[", 1)[0] == transfer.content
            )
            and not reg.word_in_category(
                quantity.measure.split("[", 1)[0],
                "quantity_container",
            )
        }
        if len(measures) != 1:
            continue
        (measure,) = measures
        if transfer.package is not None:
            rates = [q for q in store.by_kind(Quantity)
                     if _distributive_rate_source(q) and q.measure == measure]
            if any(
                sum(q.entity == package.measure and q.time == package.time
                    and q.provenance.sentence <= transfer.provenance.sentence
                    for q in rates) != 1
                for package in packages
            ):
                continue
            if any(q.entity == transfer.source and q.measure == measure
                   and q.provenance.source != "synth/container-contents"
                   for q in store.by_kind(Quantity)):
                continue
        value = _entity_total(store, reg, transfer.source, measure, log)
        if value is None:
            continue

        provenance = Provenance(
            source="synth/container-totality-transfer",
            sentence=-1,
            assumption=transfer.provenance.assumption,
            temporal_perspective=transfer.provenance.temporal_perspective,
        )
        out.append(
            Quantity(
                provenance=provenance,
                entity=transfer.destination,
                measure=measure,
                value=value,
                verb="have",
            )
        )
        out.append(
            ContainerContent(
                provenance=provenance,
                container=transfer.destination,
                content=measure,
                operation="transfer_all",
                occurrence=transfer.occurrence,
            )
        )
    return out


def _totality_event_synth(
    store: FactStore,
    reg: Registry,
    log: ArithmeticLog,
) -> list[Fact]:
    """Materialize an explicitly complete activity from compatible holdings.

    A totality surface such as ``she eats it all`` states no number.  It may
    borrow an amount only from one earlier :class:`BoundedActivityInquiry`
    for the same participant and activity.  The inquiry's content head names
    the whole; distributive per-whole rates also expose compatible measured
    contents (for example pizzas -> slices).  This preserves both legitimate
    units without making ``piece`` and ``slice`` global synonyms.

    Existing events under the target verb make the remaining amount
    underdetermined, so the synth declines instead of treating "all" as an
    additional copy.  Derived facts are excluded from their own source store,
    keeping saturation monotone and idempotent.
    """

    out: list[Fact] = []
    inquiries = list(store.by_kind(BoundedActivityInquiry))
    derived_source = "synth/totality-event"
    source_store = FactStore(
        facts=[
            fact
            for fact in store.facts
            if not (
                isinstance(fact, Quantity)
                and fact.provenance.source == derived_source
            )
        ]
    )

    for event in store.by_kind(TotalityEvent):
        matching = [
            inquiry
            for inquiry in inquiries
            if inquiry.actor == event.entity and inquiry.actor_ref and inquiry.actor_ref.resolved
            and not inquiry.actor_ref.described and inquiry.activity == event.verb
            and inquiry.occurrence < event.occurrence
        ]
        if len(matching) != 1:
            continue
        (inquiry,) = matching
        # The derived event carries a single unit, never a rate for a
        # multi-unit interval. A bare amount alone does not license parts.
        if inquiry.elapsed != 1 or not reg.word_in_category(inquiry.content, "decomposable_quantity_whole"):
            continue
        root = inquiry.content.split("[", 1)[0]

        related_measures = {root}
        for rate in source_store.by_kind(Quantity):
            if not _distributive_rate_source(rate):
                continue
            if rate.entity.split("[", 1)[0] == root:
                related_measures.add(rate.measure.split("[", 1)[0])

        theme_categories = {
            frame["theme"]
            for _category, frame in reg.selectional_frames(event.verb)
            if "theme" in frame
        }
        eligible = sorted(
            measure
            for measure in related_measures
            if any(
                reg.word_in_category(measure, category)
                for category in theme_categories
            )
        )
        if not eligible:
            continue

        # A prior event under the same activity means "all" could denote the
        # original or the remaining pool. Remaining-state reasoning is a
        # different contract, so this route refuses the ambiguity.
        if any(
            quantity.entity == event.entity
            and quantity.verb == event.verb
            and quantity.measure.split("[", 1)[0] in eligible
            for quantity in source_store.by_kind(Quantity)
        ):
            continue

        totals: dict[str, float] = {}
        for measure in eligible:
            value = _entity_total(
                source_store, reg, event.entity, measure, log
            )
            if value is None or value < 0:
                totals = {}
                break
            totals[measure] = value
        if not totals:
            continue

        for quantity in source_store.by_kind(Quantity):
            if (
                quantity.entity == event.entity
                and quantity.measure.split("[", 1)[0] in totals
            ):
                log.consumed_totality_source_keys.add(
                    (
                        quantity.entity,
                        quantity.measure,
                        quantity.verb,
                        quantity.time,
                        quantity.occurrence,
                    )
                )

        for measure, value in totals.items():
            out.append(
                Quantity(
                    provenance=Provenance(
                        source=derived_source,
                        sentence=-1,
                        assumption=event.provenance.assumption,
                    ),
                    entity=event.entity,
                    measure=measure,
                    value=value,
                    verb=event.verb,
                    time=inquiry.unit,
                    occurrence=event.occurrence,
                )
            )
    return out


def capacity_population(store, rate, reg):
    """A capacity rate applies to one stated, unqualified stock of its own containers."""
    stocks = [q for q in store.by_kind(Quantity) if q.measure == rate.entity]
    if len(stocks) != 1:
        return None
    stock = stocks[0]
    if (stock.provenance.sentence < 0 or stock.provenance.source.startswith("synth/")
            or not stock.is_state or stock.provenance.modal or stock.provenance.distributive
            or stock.provenance.assumption or stock.provenance.outside_event_frames
            or stock.time or stock.measure_qualifier or stock.provenance.temporal
            or not reg.word_in_category(stock.verb, "possession_state")
            or stock.value <= 0 or not float(stock.value).is_integer()):
        return None
    return stock


def _distributive_container_total_synth(store: FactStore, reg: Registry, log: ArithmeticLog) -> list[Fact]:
    """Distributive 'each' container totals (mining candidate distributive-
    each-totals): 'There are 40 rows of chairs. There are 20 chairs in each
    row.' / 'There are 5 boxes and each box has 8 pens.' — a per-container
    RATE (CR: entity=container noun, measure=content noun, e.g. entity=
    'row'/'box', measure='chair'/'pen' — from an ordinary SVO fold "each
    box HAS 8 pens" or from arithmetic/existential-premise-distributive's
    "20 chairs IN EACH row") composes with the container's own COUNT
    (H: any Quantity or GroupTotal whose MEASURE is that SAME container
    noun — '40 rows', '5 boxes', or a container total this very plugin
    derived on an earlier saturation round) into the group's total content:
    GroupTotal(measure=content, value=H.value * CR.value).

    Chained transitively for free by the ordinary saturation fixpoint,
    exactly like every other plugin here: a derived GroupTotal from one hop
    (measure=container) is itself a valid H for the NEXT hop — 'six chairs
    in each row; twenty rows' derives GroupTotal(chair)=120, then 'each
    chair holds five people' composes THAT total as the chair-count input
    into GroupTotal(person)=600, with no extra loop needed here (saturate()
    already reruns every plugin each round).

    UNIQUE AT EVERY HOP, never guessed:
    - CR must be a RAW premise fact (`provenance.source` not a `synth/`
      derivation, mirroring `_container_contents_synth`'s own raw-CR
      discipline) — the stated per-container rate itself, never a value
      some other synth already produced;
    - exactly one CR for the (container, content) pair — two rival stated
      rates is ambiguous, never averaged;
    - the container must not equal the content (no self-loop);
    - exactly one holder-count fact (Quantity OR GroupTotal, any source)
      for the container measure across the WHOLE store — zero is exactly
      today's decline (a per-container rate with no stated container
      count), several is a genuine ambiguity (e.g. two independent
      groups both counted in the same noun) and also declines rather than
      guess which one the rate belongs to;
    - never emits when a GroupTotal for the content measure already
      exists — a genuinely stated total (or an earlier-round derivation)
      wins; same-key disagreement is a real conflict per GroupTotal's own
      docstring, so this plugin refuses to even attempt a second value
      rather than let facts.py quarantine a spurious collision.

    THE PRECISION FIX THIS INCREMENT SHIPS (constitution rule 4): before
    this plugin existed, CR (entity=container) was the ONLY fact known for
    the content measure, so answer.py's unique-entity fold read it as if
    it were the group's total — a CONFIDENT WRONG ('20 chairs in each row'
    answered '20' for 'how many chairs are there?', gold 800). Emitting
    this GroupTotal does not, by itself, change that fold's reasoning —
    answer.py's unique-entity consumer additionally declines whenever a
    GroupTotal now exists for the measure it is about to fold a lone
    per-container entity over (see its own comment there), converting the
    latent wrong into a safe decline. The follow-up class (entity-less
    container-total asks that read this GroupTotal directly, remainder/
    fraction consumers that treat it as a pool) is a separate, later
    increment: this plugin SOLVES 0 dev-train items by design — it is
    infrastructure, not a payoff."""
    # a per-container RATE must come from a surface that actually STATES a
    # per-unit content — an ordinary SVO fold ("each box HAS 8 pens") or
    # this candidate's own distributive-existential rule ("20 chairs IN
    # EACH row"). A plain partitive existential ("40 ROWS of chairs",
    # arithmetic/existential-premise) states a TOTAL count, not a rate —
    # despite folding to the identical (entity, measure) shape by the
    # generic 'item PREP place' skeleton — so it must never be read as one
    # here: doing so would derive a spurious REVERSED total (mistaking
    # 'chairs' as the container of 'rows') and, via the unique-entity
    # guard below, wrongly decline the ordinary, already-correct "how many
    # rows are there?" reading of the very same two sentences.
    # A per-container RATE must come from a genuinely DISTRIBUTIVE surface, not
    # any container-entity fold. 'Each box has 8 pens' and 'bucket B has 30 seeds'
    # both fold to entity=container/measure=content with source='fold' — identical
    # shape, opposite meaning. Reading a specific instance's count as a per-unit
    # rate derived garbage totals (bucket seed=90, warehouse box=800) that then
    # made the GroupTotal-reading guards decline the surrounding item. The
    # existential-distributive rule ('20 chairs IN EACH row') is inherently
    # distributive; a plain fold qualifies only when learn.py tagged its subject's
    # distributive determiner ('EACH'/'every') onto the provenance.
    out: list[Fact] = []
    known_group_totals = {gt.measure for gt in store.by_kind(GroupTotal)}
    _is_rate_source = _distributive_rate_source

    rate_facts: set[int] = set()
    rates_by_pair: dict[tuple[str, str], list[Quantity]] = {}
    for q in store.by_kind(Quantity):
        if not _is_rate_source(q) or q.entity == q.measure:
            continue
        rates_by_pair.setdefault((q.entity, q.measure), []).append(q)
        rate_facts.add(id(q))

    # a CONTAINER COUNT must be the container's own stated/derived TOTAL,
    # never a fact that is itself playing the CR (per-unit rate) role for
    # some OTHER pair — a two-hop chain's middle noun ('chair' above) is
    # simultaneously the CONTENT of one rate ('row'/'chair') and the
    # CONTAINER of the next ('chair'/'person'); the first rate's own raw
    # fact happens to carry measure='chair' too, but its value (6, "per
    # row") is not a chair TOTAL and must never masquerade as one — that
    # would derive the next hop from a stale per-unit number instead of
    # the composed total, and (worse) lock in the wrong value permanently
    # once this plugin's own 'never overwrite an existing GroupTotal'
    # guard treats that wrong first answer as already resolved.
    counts_by_container: dict[str, list[float]] = {}
    uncertain = set()
    for q in store.by_kind(Quantity):
        if q.provenance.outside_event_frames:
            # The unscoped group total cannot establish which holder to omit.
            uncertain.add(q.measure)
            continue
        if id(q) in rate_facts:
            continue
        counts_by_container.setdefault(q.measure, []).append(q.value)
    for gt in store.by_kind(GroupTotal):
        if gt.members is None and not gt.restricted:
            counts_by_container.setdefault(gt.measure, []).append(gt.value)

    totals_by_content: dict[str, tuple[float, str]] = {}
    for (container, content), rates in rates_by_pair.items():
        if len(rates) != 1:
            continue  # ambiguous per-container rate — decline rather than guess
        (rate,) = rates
        if content in known_group_totals:
            continue  # a real (or earlier-round) total already wins
        counts = counts_by_container.get(container, [])
        if container in uncertain or len(counts) != 1:
            continue  # zero or ambiguous container counts — decline
        (count,) = counts
        value = evaluate(
            f"{count} * {rate.value}", {}, log,
            source="synth/distributive-container-total",
        )
        previous = totals_by_content.get(content)
        if previous is not None:
            value = evaluate(
                f"{previous[0]} + {value}", {}, log,
                source="synth/distributive-container-total-sum",
            )
        totals_by_content[content] = (value, rate.verb)
        # NOTE (mining candidate distributive-holder-enum): deliberately
        # NOT marking `rate` in `log.consumed_rate_keys` here, unlike
        # synth/container-contents below. This synth's `container`
        # pairing is keyed by measure-NAME coincidence across the WHOLE
        # store (`counts_by_container`, built from every Quantity/
        # GroupTotal regardless of what noun the entity itself is), not
        # by an actual container-noun structural role — dev-train proved
        # this fires on unrelated collisions (e.g. a stated "Bill has 60
        # toys" got paired as a bogus per-'bill' rate whenever some other
        # fact's measure happened to read 'bill'), which is harmless today
        # only because nothing downstream reads `consumed_rate_keys` yet.
        # Marking it here demoted three genuinely independent holders
        # (BROKE on dev-train: 9a46ef7a9e2e, af2909139386, f325779c365e)
        # the moment `_combined_holder_totals` started consuming the set.
        # Left as a documented non-fix, not silently dropped.
    for content, (value, verb) in totals_by_content.items():
        out.append(
            GroupTotal(
                provenance=Provenance(
                    source="synth/distributive-container-total", sentence=-1
                ),
                measure=content, value=value, verb=verb,
            )
        )
    # A modal maximum is never an ordinary contents total or a rate
    # for a second container. Preserve the population it quantifies.
    for rate in store.by_kind(BatchEvidence):
        if rate.kind != "container-capacity" or rate.marker != "distributive":
            continue
        stock = capacity_population(store, rate, reg)
        if stock is not None:
            out.append(GroupTotal(
                provenance=Provenance(source="synth/container-capacity", sentence=-1, modal=True),
                scope=rate.entity, restricted=True, verb=rate.verb, measure=rate.measure,
                value=evaluate("count * capacity", {"count": stock.value, "capacity": rate.value},
                               log, source="synth/container-capacity"),
            ))
    return out
