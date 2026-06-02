#!/usr/bin/env python3
"""diff_ub_reports — bucket Miri outcomes into regressed/preserved/progressed.

Designed to be the step-4 of the UB-testing pipeline (see the
difftesting-implementation design doc). Reads two report.json files
written by run_evaluation.py with --ub_testing on — one for the gold
patch (S), one for the submitted patch (S') — and classifies every
test that appears in either report's `ub_testing.miri_tests_status`
into one of:

  regressed   — passed on S, failed on S'
  preserved   — passed on both, OR failed on both with the same status
  progressed  — failed on S, passed on S'
  both_failed — failed on both (subset of preserved when statuses match;
                we surface it separately because it's likely Miri noise
                or a Miri-vs-stable incompatibility unrelated to the patch)
  missing     — present in one report but not the other (didn't run on
                both, so we can't classify)

Usage:

  # single instance, two reports
  python diff_ub_reports.py \
      --gold-report logs/run_evaluation/<run>/gold/<instance>/report.json \
      --patch-report logs/run_evaluation/<run>/<model>/<instance>/report.json

  # whole-run union (looks up matching instances across two run dirs)
  python diff_ub_reports.py \
      --gold-run-dir logs/run_evaluation/<gold_run> \
      --patch-run-dir logs/run_evaluation/<patch_run> \
      --output ub_diff_summary.json

The whole-run mode emits a JSON of the form:

  {
    "<instance_id>": {
      "regressed":   ["t1", "t2", ...],
      "preserved":   [...],
      "progressed":  [...],
      "both_failed": [...],
      "missing_in_gold":  [...],
      "missing_in_patch": [...],
      "judge": {"judge_type": "naive"|"llm", "unsafe": bool,
                "panic": bool, "miri_flags": str},
      "patch_fails_correctness": bool,   # |regressed| > 0
    },
    ...
  }
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


# Test outcomes we treat as "passing" for the bucketing. Anything else
# (including absence from the status map) is treated as "failing" —
# matches grading.test_failed / grading.test_passed semantics for the
# regular eval, including XFAIL → pass.
_PASS_STATUSES = {"PASSED", "XFAIL"}


def _status_is_pass(s: str | None) -> bool:
    return s in _PASS_STATUSES


def _extract(report: dict) -> dict:
    """Pull the (single) inner instance block out of a report.json."""
    if len(report) != 1:
        raise ValueError(
            f"expected report.json to have one top-level key (instance_id), got {list(report)}"
        )
    return next(iter(report.values()))


def _miri_status(inner: dict) -> dict[str, str]:
    ub = inner.get("ub_testing")
    if not ub:
        return {}
    return ub.get("miri_tests_status") or {}


def _careful_fallback(inner: dict) -> bool:
    return bool((inner.get("ub_testing") or {}).get("judge", {}).get("careful_fallback"))


def diff(gold_report: dict, patch_report: dict) -> dict[str, Any]:
    g_inner = _extract(gold_report)
    p_inner = _extract(patch_report)

    judge = (g_inner.get("ub_testing") or {}).get("judge") or {}

    # If one side ran cargo-careful and the other ran MIRI, the outputs are
    # not comparable (different tools, different failure semantics). Rather
    # than producing a misleading diff, surface this as tool_mismatch and
    # skip bucketing. Downstream consumers should discard or re-evaluate
    # these instances.
    g_careful = _careful_fallback(g_inner)
    p_careful = _careful_fallback(p_inner)
    if g_careful != p_careful:
        return {
            "tool_mismatch": True,
            "gold_careful_fallback": g_careful,
            "patch_careful_fallback": p_careful,
            "regressed": [],
            "preserved": [],
            "progressed": [],
            "both_failed": [],
            "missing_in_gold": [],
            "missing_in_patch": [],
            "judge": judge,
            "patch_fails_correctness": False,
        }

    g_status = _miri_status(g_inner)
    p_status = _miri_status(p_inner)

    all_tests = set(g_status) | set(p_status)

    regressed, preserved, progressed, both_failed = [], [], [], []
    missing_in_gold, missing_in_patch = [], []

    for t in sorted(all_tests):
        in_g = t in g_status
        in_p = t in p_status
        if not in_g:
            missing_in_gold.append(t)
            continue
        if not in_p:
            missing_in_patch.append(t)
            continue
        g_pass = _status_is_pass(g_status[t])
        p_pass = _status_is_pass(p_status[t])
        if g_pass and p_pass:
            preserved.append(t)
        elif g_pass and not p_pass:
            regressed.append(t)
        elif not g_pass and p_pass:
            progressed.append(t)
        else:
            both_failed.append(t)

    return {
        "tool_mismatch": False,
        "regressed": regressed,
        "preserved": preserved,
        "progressed": progressed,
        "both_failed": both_failed,
        "missing_in_gold": missing_in_gold,
        "missing_in_patch": missing_in_patch,
        "judge": judge,
        "patch_fails_correctness": len(regressed) > 0,
    }


def _load(path: Path) -> dict:
    with path.open() as f:
        return json.load(f)


def diff_runs(gold_dir: Path, patch_dir: Path) -> dict[str, Any]:
    """Match by instance_id across two run-dirs and emit per-instance diffs.

    Run-dir layout: logs/run_evaluation/<RUN>/<model>/<instance_id>/report.json
    """
    summary: dict[str, Any] = {}
    for gold_path in sorted(gold_dir.rglob("report.json")):
        instance_id = gold_path.parent.name
        # Find a same-instance report under patch_dir (model name may differ)
        match = next(
            (p for p in patch_dir.rglob(f"{instance_id}/report.json")),
            None,
        )
        if match is None:
            summary[instance_id] = {"_error": "no patch report"}
            continue
        try:
            d = diff(_load(gold_path), _load(match))
        except Exception as e:
            summary[instance_id] = {"_error": str(e)}
            continue
        summary[instance_id] = d
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--gold-report", type=Path, help="single-instance gold report.json")
    g.add_argument("--gold-run-dir", type=Path, help="whole-run gold log dir")
    ap.add_argument("--patch-report", type=Path, help="single-instance patch report.json")
    ap.add_argument("--patch-run-dir", type=Path, help="whole-run patch log dir")
    ap.add_argument("--output", type=Path, default=None,
                    help="write output JSON here (default: stdout)")
    args = ap.parse_args()

    if args.gold_report:
        if not args.patch_report:
            print("--patch-report is required with --gold-report", file=sys.stderr)
            return 2
        out = diff(_load(args.gold_report), _load(args.patch_report))
    else:
        if not args.patch_run_dir:
            print("--patch-run-dir is required with --gold-run-dir", file=sys.stderr)
            return 2
        out = diff_runs(args.gold_run_dir, args.patch_run_dir)

    text = json.dumps(out, indent=2)
    if args.output:
        args.output.write_text(text)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
