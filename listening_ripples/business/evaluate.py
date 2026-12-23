"""Offline risk acceptance checks against adjudicated labels. No content is sent externally."""

import argparse
import json
import math
from pathlib import Path

from listening_ripples.monitoring.analysis import rules


def ratio(good, total):
    if not total:
        return {"n": 0, "rate": None, "wilson95": None}
    r, z = good / total, 1.96
    mid = (r + z * z / (2 * total)) / (1 + z * z / total)
    radius = z * math.sqrt(r * (1 - r) / total + z * z / (4 * total**2)) / (1 + z * z / total)
    return {"n": total, "rate": r, "wilson95": [max(mid - radius, 0), min(mid + radius, 1)]}


def score(rows):
    urgent = [r for r in rows if r["gold"] == 3]
    alerts = [r for r in rows if r["sample"] == "natural" and r["predicted"] >= 2]
    recall = ratio(sum(r["predicted"] == 3 for r in urgent), len(urgent))
    precision = ratio(sum(r["gold"] >= 2 for r in alerts), len(alerts))
    passed = (
        len(rows) >= 1000
        and len(urgent) >= 100
        and (recall["rate"] or 0) >= 0.95
        and (precision["rate"] or 0) >= 0.8
    )
    return {"count": len(rows), "urgent_recall": recall, "alert_precision": precision, "passed": passed}


def evaluate(rows, predictions=False):
    groups = {}
    seen = set()
    training = {r["event"] for r in rows if r["split"] == "train"}
    for row in rows:
        if row["split"] == "train":
            continue
        if row["split"] != "test" or row["event"] in training or row["id"] in seen:
            raise ValueError("duplicate id, unknown split or event leakage")
        seen.add(row["id"])
        if row["sample"] not in ("natural", "urgent") or row["gold"] not in range(4):
            raise ValueError("invalid annotation")
        predicted = row["predicted"] if predictions else rules(row["text"]).risk
        if predicted not in range(4):
            raise ValueError("invalid prediction")
        group = row["source"] + "/" + row["language"]
        groups.setdefault(group, []).append({**row, "predicted": predicted})
    return {key: score(data) for key, data in groups.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("jsonl", type=Path)
    parser.add_argument("--predictions", action="store_true")
    args = parser.parse_args()
    with args.jsonl.open(encoding="utf-8-sig") as f:
        result = evaluate([json.loads(line) for line in f if line.strip()], args.predictions)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result or not all(x["passed"] for x in result.values()):
        raise SystemExit(1)
