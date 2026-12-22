"""A full local GSM8K DEV comparison. Only the training parquet is read."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import sys
import tempfile
from pathlib import Path

from rulekit.harness.snapshot import diff


def compare(before, after):
    """Never infer safety from the intersection of two partial snapshots."""
    if before["contract"] != after["contract"]:
        raise ValueError("DEV data, slice or evaluation contract changed")
    left, right = before["snapshot"]["items"], after["snapshot"]["items"]
    if not left or left.keys() != right.keys() or len(left) != before["contract"]["count"]:
        raise ValueError("DEV comparison requires the complete identical item set")
    if any(left[k]["expected"] != right[k]["expected"] for k in left):
        raise ValueError("DEV expectations changed")
    delta = diff(before["snapshot"], after["snapshot"])
    wrong = sum(r["outcome"] == "wrong" and left[k]["outcome"] != "wrong"
                for k, r in right.items())
    errors = sum(row["outcome"] == "errored" for row in right.values())
    changed = sum(left[k] != item for k, item in right.items())
    return dict(solved=len(delta.solved), broke=len(delta.broke), changed_items=changed,
                changed_answer=len(delta.changed_answer),
                declined_to_wrong=len(delta.decl_to_wrong), new_wrong=wrong, errors=errors,
                passed=delta.ship and not wrong and not errors)


def evaluate(root, training, split, jobs):
    # Run this file with the selected revision's src first on PYTHONPATH.
    from rulekit.data.project import load_project
    from rulekit.harness import bench, firewall

    if split not in {"dev-train", "dev-holdout"}:
        raise ValueError("Only DEV slices are supported")
    if not Path(bench.__file__).resolve().is_relative_to(root.resolve() / "src"):
        raise RuntimeError("Interpreter loaded the wrong benchmark revision")
    project = load_project(root / "projects/gsm8k")
    dataset = project.doc.primary_dataset
    spec = project.doc.datasets[dataset]["train"]
    train = firewall.load_dataset(training, spec.question, spec.answer, gold=spec.gold,
                                  group_col=spec.group)
    items = [{"id": i.id, "text": i.text, "expect": i.expect}
             for i in firewall.slice_items(train, [], split)]
    report = bench.run_suite(items, project.registry, jobs=jobs, project_dir=project.root)
    report = report.with_dev_review(project.doc, split)
    snapshot = report.to_snapshot()
    if not items or len(snapshot["items"]) != len(items):
        raise ValueError("Empty or duplicate DEV item identifiers")
    contract = dict(project=project.doc.name, dataset=dataset, split=split, count=len(items),
                    data=sha256(training.read_bytes()).hexdigest(), fields=spec.model_dump(mode="json"))
    return dict(contract=contract, snapshot=snapshot, counts=report.reviewed_counts,
                approved=len(report.approvals or {}))


def snapshot(run, root, training, split, revision, *, baseline):
    """Reuse only an exact, complete baseline. Always evaluate the candidate."""
    from rulekit import cache

    from .runner import ENVIRONMENT

    key = (revision, split, sha256(training.read_bytes()).hexdigest(),
           sha256(Path(__file__).read_bytes()).hexdigest(), ENVIRONMENT)
    if baseline:
        prior = cache.get("dev", key)
        if prior and prior["contract"]["count"] == len(prior["snapshot"]["items"]):
            print(f"{split} baseline cache hit", flush=True)
            return prior
    with tempfile.TemporaryDirectory() as temp:
        output = Path(temp) / "snapshot.json"
        stage = "baseline" if baseline else "candidate"
        run.step(f"{split}-{stage}", [
            sys.executable, str(Path(__file__).resolve()), str(root), str(training),
            split, str(run.jobs), str(output),
        ], cwd=root, env={"PYTHONPATH": str(root / "src")})
        result = json.loads(output.read_text())
    if result["contract"]["data"] != key[2]:
        raise ValueError("Training data changed during validation")
    if baseline and not result["counts"].get("errored"):
        cache.put("dev", key, result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("training", type=Path)
    parser.add_argument("split", choices=["dev-train", "dev-holdout"])
    parser.add_argument("jobs", type=int)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    result = evaluate(args.root, args.training, args.split, args.jobs)
    args.destination.write_text(json.dumps(result))
    print(args.split, result["counts"])
