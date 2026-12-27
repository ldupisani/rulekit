"""Compare the reader's proof engine to exhaustive small, synthetic worlds."""

from itertools import combinations, product

import pytest

from rulekit.kernel.model import Unit
from rulekit.kernel.participant_assignment import AssignmentLimits, supported
from rulekit.kernel.reference_identity import ReferenceIdentity


def _mentions(count):
    return [Unit(i, ()) for i in range(count)]


def _names(*names):
    return {k: ReferenceIdentity(k) for k in names}


def _oracle(domains, links):
    """Independent Cartesian product for simple named people, one component at a time."""
    expected = {u: set() for u in domains}
    for start in domains:
        group = {start}
        while True:
            before = len(group)
            for a, b, kind in links:
                if kind != "permitted" and (a in group or b in group):
                    group.update([a, b])
            if before == len(group):
                break
        ordered = sorted(group, key=lambda u: u.uid)
        for choices in product(*(domains[u] for u in ordered)):
            trial = dict(zip(ordered, choices))
            if all((trial[a] == trial[b]) == (kind == "same")
                   for a, b, kind in links if kind != "permitted" and a in group):
                expected[start].add(trial[start])
    return expected


def test_every_three_mention_topology_matches_exhaustive_projection():
    units = _mentions(3)
    identities = _names("mira", "nora", "omar")
    options = [set(), {"mira"}, {"nora", "omar"}, set(identities)]
    for edges in product([None, "permitted", "same", "distinct"], repeat=3):
        links = [(a, b, kind) for (a, b), kind in zip(combinations(units, 2), edges) if kind]
        for values in product(options, repeat=3):
            domains = dict(zip(units, values))
            answer, incomplete = supported(domains, links, identities)
            assert not incomplete
            assert answer == _oracle(domains, links), (domains, links)


def test_cycle_with_attached_branch_is_invariant_to_names_and_discovery_order():
    a, b, c, d, e = _mentions(5)
    for names in (("mira", "nora", "omar"), ("zid", "ben", "ada")):
        first, second, third = names
        identities = _names(*names)
        domains = {a: {first, second}, b: {first, second}, c: set(names), d: set(names), e: {third}}
        links = [(a, b, "distinct"), (b, c, "distinct"), (c, a, "distinct"),
                 (c, d, "distinct"), (e, d, "distinct"), (a, e, "permitted")]
        expected = _oracle(domains, links)
        assert expected[c] == {third} and expected[d] == {first, second}
        for order in (links, links[::-1], [(y, x, k) for x, y, k in links] + links):
            records = {}
            result, incomplete = supported(dict(reversed(domains.items())), order, identities,
                                           evidence=records)
            assert result == expected and not incomplete
            assert records[c].cyclic == 3 and records[c].branches > 0


@pytest.mark.parametrize("relation", ["same", "distinct"])
def test_large_chain_never_spends_the_branch_budget(relation):
    units = _mentions(1000)
    ids = _names("nora", "omar")
    domains = {u: set(ids) for u in units}
    domains[units[0]] = {"nora"}
    edges = [(u, v, relation) for u, v in zip(units, units[1:])]
    records = {}
    answer, incomplete = supported(domains, edges, ids, limits=AssignmentLimits(branches=0, depth=0),
                                   evidence=records)
    assert not incomplete
    for i, unit in enumerate(units):
        assert answer[unit] == ({"omar"} if relation == "distinct" and i % 2 else {"nora"})
    assert records[units[0]].variables == (1 if relation == "same" else len(units))
    assert records[units[0]].checks <= 4 * len(units)
    assert records[units[0]].branches == 0


def test_large_candidate_pools_do_not_require_the_cartesian_product():
    a, b = _mentions(2)
    ids = _names(*(f"actor-{i}" for i in range(150)))
    records = {}
    domains = {a: set(ids), b: set(ids)}
    result, incomplete = supported(domains, [(a, b, "distinct")], ids, evidence=records)
    assert result == domains and not incomplete
    assert records[a].checks <= 4 * len(ids) and records[a].branches == 0


def test_distinctness_needs_structural_evidence_and_identity_is_lossless():
    a, b = _mentions(2)
    bare = ReferenceIdentity("sister")
    first = ReferenceIdentity("sister", owner=ReferenceIdentity("mira"))
    second = ReferenceIdentity("sister", owner=ReferenceIdentity("omar"))
    ids = {ref.binding_key(): ref for ref in (bare, first, second)}
    domains = {a: {first.binding_key()}, b: set(ids)}
    same, _ = supported(domains, [(a, b, "same")], ids)
    distinct, _ = supported(domains, [(a, b, "distinct")], ids)
    assert same[b] == {first.binding_key()}
    assert distinct[b] == {second.binding_key()}


def test_a_component_needs_a_witness_before_any_singleton_can_be_released():
    center, a, b, c, independent = _mentions(5)
    ids = _names("nora", "omar", "mira", "ava")
    domains = {center: {"ava"}, independent: {"omar"}, a: set(ids), b: set(ids), c: set(ids)}
    links = [(u, v, "distinct") for u, v in combinations([center, a, b, c], 2)]
    exact = _oracle(domains, links)
    prior = {}
    for limit in range(5):
        proof = {}
        answer, incomplete = supported(domains, links, ids, evidence=proof,
                                       limits=AssignmentLimits(branches=limit))
        assert answer[independent] == {"omar"} and independent not in incomplete
        assert proof[center].branches <= limit
        assert all(answer[u] <= exact[u] for u in domains)
        committed = {u: values for u, values in answer.items() if len(values) == 1}
        assert all(values == exact[u] for u, values in committed.items())
        assert all(committed[u] == values for u, values in prior.items())
        prior = committed
        if not limit:
            assert not answer[center] and center in incomplete
        if limit == 1:
            assert answer[center] == {"ava"} and a in incomplete and not answer[a]
            assert proof[center].status == "unique" and proof[a].status == "incomplete"
            assert incomplete[a] == set(ids) - {"ava"}
            # The other two have a certified tie and one untested candidate.
            for u in (b, c):
                assert proof[u].status == "ambiguous" and len(answer[u]) == 2
                assert incomplete[u] == set(proof[u].unproven) == set(proof[a].witnessed)
    assert answer == exact and not incomplete


@pytest.mark.parametrize("resource", ["checks", "branches", "depth"])
def test_cutoffs_are_explicit_and_do_not_reject_an_independent_fact(resource):
    a, b, c, other = _mentions(4)
    ids = _names("nora", "omar", "mira")
    domains = {a: set(ids), b: set(ids), c: set(ids), other: {"nora"}}
    links = [(a, b, "distinct"), (b, c, "distinct"), (c, a, "distinct")]
    evidence = {}
    answer, incomplete = supported(domains, links, ids, limits=AssignmentLimits(**{resource: 0}),
                                   evidence=evidence)
    assert incomplete == {u: set(ids) for u in (a, b, c)}
    assert not any(answer[u] for u in incomplete)
    assert evidence[a].limit == resource and evidence[a].status == "incomplete"
    assert answer[other] == {"nora"} and evidence[other].limit is None
