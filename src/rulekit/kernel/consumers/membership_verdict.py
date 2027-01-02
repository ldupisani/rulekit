"""Class membership and tense-specific role questions from Membership or Atom.

⚠ TIME-SCOPED: this consumer lived BELOW the temporal origo, so it has
always received the time-FILTERED store. It registers `time_scoped=True`
and is dispatched after the origo; without the flag it would silently
answer from unfiltered facts.
"""

from __future__ import annotations

from . import ConsumerContext, consumer
from ..membership import asserted_memberships, class_claims


@consumer("membership-verdict", time_scoped=True, batch_kinds=(), fact_kinds=(),
          selectors=(asserted_memberships, class_claims))
def membership_verdict(ctx: ConsumerContext):
    from ..answer import Answer
    from ..membership import asserted_memberships, class_claims
    from ..source_coverage import uncovered_units

    member, collection = ctx.query["member"], ctx.query["collection"]
    singular = ctx.reg.plural_to_singular.get(collection, collection)
    # AN UNREAD NAME IS A DECLINE — "BINDABLE is not READ", for names.
    #
    # Value-accounting already declines on an unread NUMBER. A dropped name
    # carries no digits, so no numeric guard can see it; this is that same
    # contract for the one kind of value this consumer binds. It fires when
    # the question STATES something the query never read — "Is Mary a student
    # AT YALE?" binds member='mary'/coll='student' and would otherwise answer
    # about Mary-as-student-generally, ignoring the restriction.
    #
    # It is NOT what keeps the member slot honest — `at_start` on the ask's
    # fronted auxiliary does that (see ask/is-membership). This guard was
    # written first, against the witness "Is it true that Jim is a Knicks
    # player?", and it was INCOMPLETE: keyed on an unread NAME, it sailed
    # straight past "...that THE PILOT is a Knicks player", which has no name
    # to be unread and still committed 'no' about the Knicks. The witness was
    # closed and the class left open, one value-kind over. The two now sit at
    # the right levels — the ask decides WHICH construction it may read, this
    # decides whether the reading used everything the question said.
    named = {u.features["fold"] for u in ctx.question.units if u.sense() == "name"}
    unread = named - {member}
    if unread:
        return Answer(
            "decline", None,
            f"question names {sorted(unread)!r} but the membership query is "
            f"about {member!r} — an unread name",
        )
    # An occupational or institutional role can change over time. Keep
    # ordinary class entailment independent of this role-specific check.
    role = ctx.reg.word_in_category(ctx.query.get("collection_head", singular), "situated_role")
    if role and uncovered_units(ctx.question, ctx.match.consumed):
        return Answer("decline", None, "the role question contains an unread restriction")

    # Require the exact class key across both encodings. A qualified
    # predicate is never evidence for a shorter one by prefix alone.
    if role:
        claims = asserted_memberships(ctx.store, ctx.reg, member, singular,
                                      ctx.query.get("evidence_temporal_perspective"))
    else:
        claims = [f for key, f in class_claims(ctx.store)
                  if key == (member, singular) and not f.provenance.modal]
    if len({f.polarity for f in claims}) > 1:
        return Answer("decline", None, "conflicting membership claims")
    if claims:
        return Answer("verdict", "yes" if claims[0].polarity else "no", "membership fact")
    return Answer("verdict", "undetermined", "no membership fact either way")
