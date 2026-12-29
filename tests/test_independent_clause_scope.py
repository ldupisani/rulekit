"""Synthetic scope contrasts and composition of reviewed independent clauses."""
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario, generate_candidate
from rulekit.generation.ask_coverage import AskCoverage
from rulekit.generation.reviews import read_review_history, review_needs_attention
from rulekit.kernel.engine import solve
from rulekit.kernel.model import Before, Quantity


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/curated"))


def test_independent_clauses_preserve_both_sources(project):
    """Use real clause witnesses, including ones with required prior context."""
    coverage = AskCoverage.read(project.root)
    targets = {name for bucket in coverage.targets.values() for name in bucket}
    examples, retired = {}, {}
    for row in read_review_history(project, 100_000):
        if (row.get("review_kind") == "premise" and row["verdict"] == "valid"
                and not review_needs_attention(row)):
            pool = retired if row.get("review_status") == "resolved" else examples
            pool.setdefault(row["target_rule"], row)

    def evidence(result, rule):
        return [(type(f), f.key(), f.value_part(), f.provenance.temporal_perspective,
                 f.provenance.modal, f.provenance.assumption)
                for f in result.facts() if f.provenance.source == rule and getattr(f, "entity", "") != "tova"]

    for rule in project.registry.rules:
        if not rule.independent_clause:
            continue
        assert rule.id in targets, rule.id
        row = examples.get(rule.id)
        if row is None:
            # An old reading may have been retired while the grammatical
            # clause is still supported. Reuse only its surface as a stress
            # test. Require separate proof of the new semantics from the
            # current reader, without assigning it a human verdict.
            row = retired[rule.id]
            recall = next(t for t in coverage.targets["direct"][rule.id]
                          if t.verification == "recall" and t.evidence == "proof")
            current = solve(f"{recall.premise} {recall.question}", project.registry)
            assert current.answer.committed and current.value == recall.expect
            assert any(f.provenance.source == rule.id for step in current.answer.proof.steps
                       for f in step.evidence)
        clause = row["sentence"].strip().rstrip(".;:,")
        before, after = row["context_before"], row["context_after"]

        def read(body):
            return solve(" ".join([*before, body, *after, "How many chores did Tova do?"]),
                         project.registry, tracing=False)

        earlier = read(clause + ".")
        joined = read(clause + " and Tova did 2 chores.")
        assert len(joined.premises) == len(earlier.premises) + 1, (rule.id, clause)
        original = evidence(earlier, rule.id)
        assert original and evidence(joined, rule.id) == original, (rule.id, clause)
        assert any(q.entity == "tova" and q.measure == "chore" and q.value == 2
                   for q in joined.store.by_kind(Quantity)), (rule.id, clause)


@pytest.mark.parametrize("connector,expected", [("Before", None), ("After", 3)])
def test_narrated_time_does_not_move_pronouns(project, connector, expected):
    story = f"{connector} Mira bought five books, she sold two books. "
    result = solve(story + "How many books does Mira have?", project.registry)
    assert result.value == expected
    assert result.store.by_kind(Before)
    assert solve(story + "How many books did Mira buy?", project.registry).value == 5
    assert solve(story + "How many books did Mira sell?", project.registry).value == 2


@pytest.mark.parametrize(("text", "value"), [
    ("Before Mira bought 5 books yesterday, she sold 2 books today. How many books does Mira have?", None),
    ("Mira had 100 dollars. Her balance decreased by 20 euros. How many dollars does Mira have?", None),
    ("Mira had 100 dollars. Her balance decreased by 20 dollars. How many dollars will Mira have?", None),
    ("Mira had 100 dollars. Her balance decreases by 20 dollars. How many dollars did Mira have?", None),
    ("Mira earned 100 dollars. How many dollars did Mira earn each week?", None),
    ("Mira earned 100 dollars. How many dollars did Mira earn annually?", None),
    ("Mira had 5 crayons in a canister. She emptied the canister. How many crayons are in a canister?", None),
    ("Before Mira ate 3 apples, she had 10 apples. How many apples does Mira have?", 7),
    ("After Mira ate 3 apples, she had 10 apples. How many apples does Mira have?", None),
    ("Until Mira bought 5 books, she sold 2 books. How many books does Mira have?", None),
    ("Mira had 100 dollars. Her balance decreased by 20 dollars. How many dollars did Mira have at first?", 100),
    ("Mira had 100 dollars. Her balance decreased by 20 dollars. How many dollars did Mira have originally?", 100),
    ("Mira had 100 dollars. She reduced her balance by 20 dollars. How many dollars does Mira have?", 80),
    ("Mira had 100 points. Her score decreased by 20 points. How many points does Mira have?", 80),
    ("Mira had 100 dollars. She decreased her budget by 20 dollars. How many dollars does Mira have?", None),
    ("Mira had 100 dollars. Her score decreased by 20 dollars. How many dollars does Mira have?", 100),
    ("Mira had 100 dollars. Her rating increased by 20 dollars. How many dollars does Mira have?", 100),
    ("Mira earns 500 dollars. Mira got a 50 dollar raise. How much did Mira earn?", None),
    ("Mira earned 500 dollars. Mira got a 50 dollar raise. How much does Mira earn?", None),
    ("A shirt costs 20 dollars. Mira has a 5 dollar coupon. How much did Mira pay for the shirt?", None),
    ("A shirt costs 20 dollars. Mira used a 5 euro coupon on the shirt. How much did Mira pay for the shirt?", None),
    ("A shirt costs 20 dollars. Mira used a 5 dollar coupon on the coat. How much did Mira pay for the shirt?", None),
    ("A meal costs 20 dollars. Mira left a 4 dollar tip. How much did Mira pay in total?", None),
    ("Mira paid 20 dollars for a meal. Nora left a 4 dollar tip. How much did Mira pay in total?", None),
    ("Mira paid 20 dollars for a meal. Mira left a 4 euro tip. How much did Mira pay in total?", None),
    ("A ticket costs 40 dollars. Mira paid a 10 dollar fine. How much did Mira pay in total?", None),
    ("Mira paid 40 dollars for a ticket. Mira paid a 5 dollar fee. How much did Mira pay in total?", 45),
    ("Mira paid 40 dollars for a ticket. Mira paid a 5 euro fee. How much did Mira pay in total?", None),
    ("The store priced the lamp at 35 dollars. The shop discounted the lamp by 5 dollars. "
     "How much does the lamp cost?", None),
    ("A coat costs 60 dollars. The store discounted the coat by 10 euros. How much does the coat cost?", None),
    ("Mira earns 8 dollars an hour for 5 hours. How many dollars does Mira earn per hour?", 8),
    ("Mira earns 8 dollars an hour for 5 hours. How much does Mira earn each hour?", 8),
    ("Mira earns 8 dollars an hour for 5 hours. How many dollars does Mira earn each day?", None),
    ("Mira earns 8 dollars an hour for 5 hours. How many dollars did Mira earn?", None),
    ("Mira saves 100 dollars annually for 3 years. How many dollars does Mira save annually?", 100),
    ("Mira saves 100 dollars annually for 3 years. How many dollars does Mira save each year?", 100),
    ("Mira saves 100 dollars annually for 3 years. How many dollars does Mira save monthly?", None),
    ("Mira reads 3 pages daily for 7 days. How many pages does Mira read each day?", 3),
    ("Mira works overtime for 3 hours. How many hours did Mira work?", None),
    ("Mira worked overtime for 3 hours. How many hours did Mira work in total?", None),
    ("Mira worked overtime for 3 hours on Monday and 4 hours on Tuesday. How many hours does Mira work on Monday?", None),
    ("Mira worked overtime for 3 hours on Monday and 4 hours on Tuesday. How many hours did Mira work on Tuesday?", 4),
    ("Mira walks 5 miles north. How far north did Mira walk?", None),
    ("Mira walks 5 miles north. How many miles did Mira walk in total?", None),
    ("Mira walked 8 miles north and 3 miles south. How many miles did Mira walk in total?", 11),
    ("The hall seats 20 people. How many people can the hall house?", None),
    ("The hall seated 20 people. How many people can the hall seat?", None),
    ("Each bus seats 6 people. How many people can 5 buses sleep?", None),
    ("Mira had 12 crayons in a canister. She emptied a canister. How many crayons are in the canister?", None),
    ("Mira had 12 crayons in a canister. She emptied the canister. How many crayons were in the canister?", None),
    ("Mira had 12 crayons in a canister. She emptied the canister. How many crayons does Mira have?", None),
    ("The woman has 7 books. How many books are hers?", 7),
    ("The man has 7 books. How many books are hers?", None),
    ("The girls have 7 books. How many books are theirs?", 7),
    ("The girls have 7 books. How many books are hers?", None),
    ("Mira bought 7 books. How many books are hers?", None),
])
def test_event_and_participant_boundaries(project, text, value):
    result = solve(text, project.registry)
    if value is None:
        assert not result.answer.committed, (text, result.value)
    else:
        assert result.value == value, result.answer.reason
        assert not result.deficiencies()


@pytest.mark.parametrize("seed", [17, 29, 43])
def test_generated_identity_links_and_activities(project, seed):
    for name in ("actor-metric-decrease", "possessed-metric-decrease", "possessed-metric-increase"):
        candidate = generate_candidate(project, rule_id=f"arithmetic/{name}", seed=seed, generation_mode="strict")
        assert candidate.clean_reading
        facts = solve(candidate.to_json()["text"], project.registry).store.by_kind(Quantity)
        opening, change = facts
        assert (opening.entity_ref, opening.measure) == (change.entity_ref, change.measure)
        assert change.metric
    for name in ("how-many-are-possessive-pronoun", "how-many-venue-can-accommodate",
                 "how-many-counted-venues-can-accommodate"):
        result = generate_ask_scenario(project, ask_id=f"ask/{name}", seed=seed, scenario_mode="answerable")
        assert result.minimal and result.answer["value"] is not None
