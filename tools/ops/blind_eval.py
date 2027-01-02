"""Local scoring only. No model, research text, repository lookup or deployment."""
import argparse
import hashlib
import json
from pathlib import Path
import re

# An ID is a candidate, never evidence of publication, approval or a correct answer.
CASES = {"P": 358, "T": 359, "N": 360, "V": 362, "K": 363}
ROUNDS = 4
POLICY = {
    "version": 1, "candidates": CASES, "items_per_role": ROUNDS,
    "positive_per_role": 2, "min_correct": 3, "max_v_misses": 0,
    "max_v_false_alarms": 0, "max_gap": 0,
}


def require(condition):
    if not condition:
        raise ValueError("invalid or changed evaluation input")


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def check_rows(rows, fields):
    require(type(rows) is dict and len(rows) == len(CASES) * ROUNDS)
    for key, row in rows.items():
        require(re.fullmatch("[a-f0-9]{16}", key) and type(row) is dict and set(row) == fields)


def freeze(plan, truth):
    """Publish only this digest to an independent record before collecting replies."""
    check_rows(plan, {"role", "pr", "input_sha256"})
    require(len({row["input_sha256"] for row in plan.values()}) == len(plan))
    for row in plan.values():
        require(row["role"] in CASES and type(row["pr"]) is int and row["pr"] == CASES[row["role"]])
        require(re.fullmatch("[a-f0-9]{64}", row["input_sha256"]))
    require(type(truth) is dict and set(truth) == {"nonce", "answers"})
    require(re.fullmatch("[a-f0-9]{64}", truth["nonce"]) and len(set(truth["nonce"]))>1)
    answers = truth["answers"]
    require(type(answers) is dict and answers.keys() == plan.keys())
    require(all(type(value) is bool for value in answers.values()))
    for role in CASES:
        labels = [answers[key] for key, item in plan.items() if item["role"] == role]
        require(len(labels) == ROUNDS and sum(labels) == POLICY["positive_per_role"])
    return digest([POLICY, plan, truth])


def score(plan, truth, responses, expected):
    require(freeze(plan, truth) == expected)
    check_rows(responses, {"claude", "codex"})
    require(responses.keys() == plan.keys())
    require(all(type(value) is bool for row in responses.values() for value in row.values()))
    result = {}
    for role in CASES:
        ids = [k for k, v in plan.items() if v["role"] == role]
        stats = {}
        for engine in ("claude", "codex"):
            misses = sum(truth["answers"][k] and not responses[k][engine] for k in ids)
            extra = sum(not truth["answers"][k] and responses[k][engine] for k in ids)
            stats[engine] = {"correct": ROUNDS - misses - extra, "misses": misses, "false_alarms": extra}
        c = stats["codex"]
        ok = c["correct"] >= max(POLICY["min_correct"], stats["claude"]["correct"] - POLICY["max_gap"])
        if role == "V":
            ok = ok and c["misses"] <= POLICY["max_v_misses"] and c["false_alarms"] <= POLICY["max_v_false_alarms"]
        result[role] = dict(stats, passed=ok)
    return {"roles": result, "passed": all(row["passed"] for row in result.values())}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("plan", type=Path)
    ap.add_argument("truth", type=Path)
    ap.add_argument("--responses", type=Path)
    ap.add_argument("--expected")
    args = ap.parse_args(argv)
    if (args.responses is None) != (args.expected is None):
        ap.error("both --responses and --expected required")
    def load(path):
        return json.loads(path.read_bytes(), object_pairs_hook=unique)
    try:
        data = load(args.plan), load(args.truth)
        if args.responses is None:
            print("PIN", freeze(*data))
            return 0
        raw = args.responses.read_bytes()
        report = score(*data, json.loads(raw, object_pairs_hook=unique), args.expected)
        report.update(expected=args.expected, responses_sha256=hashlib.sha256(raw).hexdigest())
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        ap.error("invalid evaluation input or commitment")
    print(json.dumps(report, sort_keys=True))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
