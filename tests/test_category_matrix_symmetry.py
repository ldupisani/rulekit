"""Compare both Explore endpoints with the compiled curated contracts."""
from pathlib import Path

import pytest

from rulekit.generation.representations import build_compatibility_matrix
from rulekit.mcp.server import GenerationMCPServer


@pytest.fixture(scope="module")
def workbench():
    project = Path(__file__).resolve().parents[1] / "projects/curated"
    return GenerationMCPServer(project).workbench


def pinned(wb, table, role, row, col, query):
    view = build_compatibility_matrix(
        wb.project, wb.explore_index(), table=table, role=role,
        query=query, scope="exact", pin_row=row, pin_col=col, limit=4,
    )
    assert view["rows"][0]["category"] == row
    assert view["cols"][0]["category"] == col
    return view["rows"][0]["cells"][0]


def test_every_compiled_pair_is_reachable_from_both_ends(workbench):
    reg = workbench.project.registry
    overview = build_compatibility_matrix(workbench.project, workbench.explore_index())
    for table in overview["tables"]:
        for row, targets in getattr(reg, table).items():
            roles = (targets.items() if table == "selectional_roles"
                     else [(None, col) for col in targets])
            for role, col in roles:
                left = pinned(workbench, table, role, row, col, row)
                right = pinned(workbench, table, role, row, col, col)
                assert left == right, (table, role, row, col)
                assert left["status"] in {"declared", "inherited"}
                if role:
                    assert left["explicit_only"] == (row in reg.explicit_frame_categories)
                    assert left["role_number"] == reg.selectional_role_number(row, role)


def test_every_narrowed_role_supersedes_the_broader_target(workbench):
    reg = workbench.project.registry
    for row, frame in reg.selectional_roles.items():
        for role, target in frame.items():
            parent_target = next((
                reg.selectional_roles[p][role] for p in reg.cat_ancestors(row)[1:]
                if role in reg.selectional_roles.get(p, {})
            ), None)
            if not parent_target or parent_target == target:
                continue
            cell = pinned(workbench, "selectional_roles", role, row, parent_target, row)
            assert cell["status"] in {"outside", "overlap", "disjoint"}
            assert cell["effective_target"] == target
            assert cell["superseded"]["target"] == parent_target
            assert cell["superseded"]["source"]


@pytest.mark.parametrize("row,col,role,target", [
    ("cultivation_quantity_verb", "output_quantity_product", "theme", "plantable_quantity_object"),
    ("written_production_verb", "plantable_quantity_object", "theme", "output_quantity_product"),
    ("information_acquisition_verb", "animal", "theme", "information_quantity_object"),
    ("information_acquisition_verb", "feline_source", "actor", "person"),
])
def test_sibling_targets_cannot_reopen_a_parent(workbench, row, col, role, target):
    cell = pinned(workbench, "selectional_roles", role, row, col, col)
    assert cell["status"] == "outside"
    assert cell["effective_target"] == target
    assert cell["superseded"] and not cell["disjoint"]
    view = build_compatibility_matrix(workbench.project, workbench.explore_index(),
                                      query=col, role=role, scope="exact", limit=60)
    assert row not in {r["category"] for r in view["rows"]}


def test_overlap_is_evidence_for_individual_members_only(workbench):
    cell = pinned(workbench, "selectional_roles", "activity",
                  "dining_account_participation_action", "group_occasion", "group_occasion")
    assert cell["status"] == "overlap"
    assert "dinner" in cell["overlap_samples"]
    assert "meeting" not in cell["overlap_samples"]
    assert not cell["disjoint"]


def test_direction_and_lexical_sense_are_preserved(workbench):
    reg = workbench.project.registry
    assert reg.partitive_compatibility_pairs("slice", "bread")
    assert not reg.partitive_compatibility_pairs("bread", "slice")
    assert reg.measure_holder_compatibility_pairs("salt", "water")
    assert not reg.measure_holder_compatibility_pairs("water", "salt")
    assert "mass_unit" in reg.category_disjoint["currency"]
    assert not any(
        reg.word_in_category("pound", "currency", sub_sense=sense)
        and reg.word_in_category("pound", "mass_unit", sub_sense=sense)
        for sense in reg.word_sub_senses["pound"]
    )


def test_index_preserves_relationship_direction_and_reciprocity(workbench):
    reg = workbench.project.registry
    index = workbench.explore_index()
    for child, parent in reg.category_parents.items():
        assert child in index.category_children[parent]
    for union, includes in index.category_includes.items():
        for member in includes:
            assert union in index.category_included_by[member]
    for category, opposite in reg.category_antonyms.items():
        assert reg.category_antonyms[opposite] == category
    for category, excluded in reg.category_disjoint.items():
        for other in excluded:
            assert category in reg.category_disjoint[other]
    for edges in index.relationships.values():
        for edge in edges:
            for _, endpoint in edge["participants"]:
                assert edge in index.relationships[endpoint], (endpoint, edge)


def test_each_effective_target_accepts_only_its_own_descendants(workbench):
    """Check every column an overridden parent could have supplied, including unions."""
    reg = workbench.project.registry
    index = workbench.explore_index()

    def includes(category):
        pending = [category]
        seen = set()
        while pending:
            current = pending.pop()
            if current not in seen:
                seen.add(current)
                pending.extend(index.category_children.get(current, ()))
                pending.extend(index.category_includes.get(current, ()))
        return seen

    for row, frame in reg.selectional_roles.items():
        for role, target in frame.items():
            parents = {reg.selectional_roles[parent][role]
                       for parent in reg.cat_ancestors(row)[1:]
                       if role in reg.selectional_roles.get(parent, {})} - {target}
            if not parents:
                continue
            eligible = includes(target)
            candidates = set.union(*(includes(p) for p in parents))
            for col in sorted({f[role] for f in reg.selectional_roles.values()
                               if role in f} & candidates):
                cell = pinned(workbench, "selectional_roles", role, row, col, col)
                if col in eligible:
                    assert cell["status"] in {"declared", "inherited"}, (row, col)
                else:
                    assert cell["status"] in {"overlap", "outside", "disjoint"}, (row, col)
                    assert cell["superseded"]["target"] in parents
