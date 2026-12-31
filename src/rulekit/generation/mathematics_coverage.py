"""An on-demand Designer audit. Plans and reviews never enter interpretation."""

from ..kernel.calculations.capabilities import inventory
from .ask_generation import generate_ask_scenario
from .ask_verification import reviewed_operation
from .composition import composition_coverage
from .fillers import GenerationError
from .reviews import PASSING_REPLAYS, _is_clean_valid_review, _live_ask_reviews, review_replay


def operation_coverage(project, ask_id, *, seed=17):
    """Keep trials separate even where the grammar has only one request form."""
    rows = [row for row in inventory(project.registry.notation) if ask_id in row["readers"]]
    if not rows:
        raise ValueError("Choose a mathematical reader")
    reviewed = {
        (report["form"], report["generation_path"]): report
        for report in composition_coverage(project, ask_id, seeds=(seed,))
    }
    direct = {}
    for review in _live_ask_reviews(project):
        saved = review["ask_scenario"]
        expected = reviewed_operation(saved)
        if (
            saved["target_ask"] == ask_id
            and not saved.get("premise_review_ids")
            and expected
            and not review.get("replacement_review_id")
        ):
            key = (
                saved["ask_form"],
                expected,
                saved["text"],
                saved.get("reference_year"),
                saved.get("interpretation"),
            )
            direct.setdefault(key, review)
    for row in rows:
        row["paths"] = [path for path in row["paths"] if path["reader"] == ask_id]
        for path in row["paths"]:
            path.update(fresh=False, verified_review=None, compatible=None, failure=None)
            report = reviewed.get((path["form"], path["generation_path"]))
            if report:
                (trial,) = report["trials"]
                path.update(
                    compatible=report["combinations"],
                    reviewed=trial["answered"],
                    verified_review=trial.get("verified_review"),
                    reviewed_document=trial.get("text"),
                    failure=trial.get("reason"),
                )
            try:
                sample = generate_ask_scenario(
                    project,
                    ask_id=ask_id,
                    ask_form=path["form"],
                    generation_path=path["generation_path"],
                    scenario_mode="answerable",
                    seed=seed,
                )
            except GenerationError as error:
                path.update(fresh_failure=str(error))
                continue
            path.update(fresh=True, fresh_document=sample.text)
            if not report:
                key = (
                    sample.ask_form,
                    row["operation"],
                    sample.text,
                    sample.reference_year,
                    sample.interpretation,
                )
                saved = direct.get(key)
                if not saved or not _is_clean_valid_review(saved):
                    continue
                scenario = saved["ask_scenario"]
                check, answer = scenario["verification"], scenario["answer"]
                if (
                    check.get("expected_assumptions") is not None
                    and check.get("expected_exact") == answer.get("exact_value")
                    and check.get("expected_structured") == answer.get("structured")
                    and review_replay(project, saved)["status"] in PASSING_REPLAYS
                ):
                    path["verified_review"] = saved["id"]
    return dict(reader=ask_id, seed=seed, operations=rows)
