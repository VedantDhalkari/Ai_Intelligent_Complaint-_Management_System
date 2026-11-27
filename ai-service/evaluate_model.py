"""Run a small, repeatable local Qwen classification evaluation."""
import argparse
import csv
import json
import os
from collections import Counter
from datetime import datetime
from pathlib import Path

import requests
from qwen_service import QWEN_MODEL, analyze

HERE = Path(__file__).resolve().parent
CATEGORIES = ["IT", "Infrastructure", "Electricity", "Water", "Cleanliness", "Security", "Other"]
URGENCIES = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]


def accuracy(correct, total):
    return round((correct / total) * 100, 2) if total else None


def evaluate(cases):
    rows = []
    category_matrix = {label: Counter() for label in CATEGORIES}
    urgency_matrix = {label: Counter() for label in URGENCIES}
    category_totals = Counter()
    category_hits = Counter()
    urgency_totals = Counter()
    urgency_hits = Counter()

    for index, case in enumerate(cases, start=1):
        try:
            result = analyze(case["title"], case["description"], case["location"])
        except requests.RequestException as exc:
            raise SystemExit(
                f"Evaluation stopped at case {case['id']}: cannot reach Ollama/Qwen at "
                f"{os.getenv('OLLAMA_URL', 'http://localhost:11434')}. Start Ollama, confirm "
                f"the QWEN_MODEL tag is installed, and rerun. No accuracy report was written. ({exc})"
            ) from None
        expected_category = case["expectedCategory"]
        expected_urgency = case["expectedUrgency"]
        predicted_category = result["category"]
        predicted_urgency = result["urgency"]
        category_correct = predicted_category == expected_category
        urgency_correct = predicted_urgency == expected_urgency
        category_totals[expected_category] += 1
        urgency_totals[expected_urgency] += 1
        category_hits[expected_category] += int(category_correct)
        urgency_hits[expected_urgency] += int(urgency_correct)
        category_matrix[expected_category][predicted_category] += 1
        urgency_matrix[expected_urgency][predicted_urgency] += 1
        rows.append({
            "id": case["id"],
            "title": case["title"],
            "expectedCategory": expected_category,
            "predictedCategory": predicted_category,
            "categoryCorrect": category_correct,
            "categoryConfidence": result["categoryConfidence"],
            "expectedUrgency": expected_urgency,
            "predictedUrgency": predicted_urgency,
            "urgencyCorrect": urgency_correct,
            "urgencyConfidence": result["urgencyConfidence"],
            "qualityPassed": result["qualityPassed"],
            "fallbackUsed": "Fallback analysis" in result.get("reason", ""),
            "reason": result.get("reason", ""),
        })
        print(f"[{index}/{len(cases)}] {case['id']}: category={'OK' if category_correct else 'MISS'}, urgency={'OK' if urgency_correct else 'MISS'}", flush=True)

    category_correct_total = sum(category_hits.values())
    urgency_correct_total = sum(urgency_hits.values())
    summary = {
        "model": QWEN_MODEL,
        "evaluatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "caseCount": len(rows),
        "categoryAccuracyPercent": accuracy(category_correct_total, len(rows)),
        "urgencyAccuracyPercent": accuracy(urgency_correct_total, len(rows)),
        "categoryCorrect": category_correct_total,
        "urgencyCorrect": urgency_correct_total,
        "fallbackCount": sum(row["fallbackUsed"] for row in rows),
        "categoryAccuracyByExpectedLabel": {k: {"correct": category_hits[k], "total": category_totals[k], "accuracyPercent": accuracy(category_hits[k], category_totals[k])} for k in CATEGORIES},
        "urgencyAccuracyByExpectedLabel": {k: {"correct": urgency_hits[k], "total": urgency_totals[k], "accuracyPercent": accuracy(urgency_hits[k], urgency_totals[k])} for k in URGENCIES},
        "categoryConfusionCounts": {k: dict(v) for k, v in category_matrix.items()},
        "urgencyConfusionCounts": {k: dict(v) for k, v in urgency_matrix.items()},
        "confidenceNote": "Confidence values are model-reported estimates; this evaluation does not establish calibration.",
        "datasetNote": "Synthetic reference labels should be reviewed by the project team before reporting results.",
    }
    return rows, summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=HERE / "evaluation_cases.json")
    parser.add_argument("--output-dir", type=Path, default=HERE / "evaluation-results")
    args = parser.parse_args()
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    if not cases:
        raise SystemExit("Evaluation case file is empty.")
    for case in cases:
        if case.get("expectedCategory") not in CATEGORIES or case.get("expectedUrgency") not in URGENCIES:
            raise SystemExit(f"Invalid expected label in case {case.get('id', '<unknown>')}.")

    rows, summary = evaluate(cases)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    csv_path = args.output_dir / f"predictions-{stamp}.csv"
    json_path = args.output_dir / f"summary-{stamp}.json"
    with csv_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    json_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nCategory accuracy: {summary['categoryCorrect']}/{summary['caseCount']} ({summary['categoryAccuracyPercent']}%)")
    print(f"Urgency accuracy:  {summary['urgencyCorrect']}/{summary['caseCount']} ({summary['urgencyAccuracyPercent']}%)")
    print(f"Fallback responses: {summary['fallbackCount']}")
    print(f"CSV: {csv_path}")
    print(f"Summary: {json_path}")


if __name__ == "__main__":
    main()
