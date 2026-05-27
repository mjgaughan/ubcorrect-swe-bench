"""Pre-compute LLM JudgeResult artifacts for a (dataset, predictions) pair.

Runs the LLM judge once per (gold_patch, prediction.model_patch) pair
and writes <out_dir>/<instance_id>.json. The harness consumes that
directory via --ub_judge_artifacts_dir so both gold and prediction
containers get the same pinned MIRI command -- that's how the
differential signal stays meaningful.

usage:

    python -m tools.precompute_ub_judge \\
        --dataset_name user2f86/rustbench \\
        --predictions model_under_test_preds.jsonl \\
        --out_dir logs/ub_judge/2026-05-19 \\
        --model gpt-4o-mini-2024-07-18

--dataset_name accepts anything that load_swebench_dataset accepts: a
HuggingFace repo name (e.g. "user2f86/rustbench"), a local .jsonl/.json
file with full SWE-bench instance fields, or a local .parquet file.
Only the instance IDs present in --predictions are fetched/filtered.

The orchestrator (tools/run_ub_pipeline.sh) calls this before invoking
the harness; you can also invoke it standalone to inspect / re-use the
artifacts across runs.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from swebench.harness.test_spec.llm_judge import (
    DEFAULT_MODEL,
    judge_patches,
    write_sidecar,
)
from swebench.harness.utils import load_swebench_dataset

logger = logging.getLogger("precompute_ub_judge")


def _load_jsonl(path: str) -> list[dict]:
    out = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset_name",
        required=True,
        help=(
            "HuggingFace dataset repo (e.g. 'user2f86/rustbench') or a local "
            ".jsonl/.json/.parquet file with full SWE-bench instance fields. "
            "Only the instance IDs present in --predictions are fetched."
        ),
    )
    parser.add_argument(
        "--split",
        default="train",
        help="HuggingFace dataset split to load (default: 'train').",
    )
    parser.add_argument(
        "--predictions",
        required=True,
        help="Predictions JSONL: each row has instance_id, model_name_or_path, model_patch.",
    )
    parser.add_argument("--out_dir", required=True, help="Where to drop <instance_id>.json artifacts.")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="litellm model string.")
    parser.add_argument(
        "--max_workers",
        type=int,
        default=1,
        help="Parallel LLM calls. Default 1 avoids rate limits; raise with care.",
    )
    parser.add_argument(
        "--rps",
        type=float,
        default=0.5,
        help=(
            "Maximum requests per second across all workers. "
            "Default 0.5 (one request every 2 s). Set 0 to disable throttling."
        ),
    )
    parser.add_argument(
        "--skip_existing",
        action="store_true",
        help="If a sidecar already exists for this instance_id, skip the LLM call.",
    )
    parser.add_argument(
        "--instance_ids",
        nargs="+",
        default=None,
        help="If set, only judge these instance_ids (intersected with predictions).",
    )
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    predictions = _load_jsonl(args.predictions)

    # Collect the instance IDs we actually need before hitting HF.
    requested = set(args.instance_ids) if args.instance_ids else None
    needed_ids = [
        pred["instance_id"]
        for pred in predictions
        if pred.get("instance_id") and (requested is None or pred["instance_id"] in requested)
    ]
    if not needed_ids:
        logger.error("No matching instance IDs found in predictions; nothing to do.")
        return 1

    logger.info(
        "Fetching %d instance(s) from dataset '%s'...",
        len(needed_ids),
        args.dataset_name,
    )
    dataset = {
        row["instance_id"]: row
        for row in load_swebench_dataset(args.dataset_name, split=args.split, instance_ids=needed_ids)
    }

    targets: list[tuple[dict, dict]] = []
    for pred in predictions:
        iid = pred.get("instance_id")
        if not iid:
            continue
        if requested is not None and iid not in requested:
            continue
        inst = dataset.get(iid)
        if not inst:
            logger.warning("prediction %s not found in dataset '%s', skipping", iid, args.dataset_name)
            continue
        if args.skip_existing and (out_dir / f"{iid}.json").exists():
            logger.info("[skip] %s — sidecar already exists", iid)
            continue
        targets.append((inst, pred))

    logger.info(
        "judging %d (instance, prediction) pairs with model=%s, max_workers=%d",
        len(targets),
        args.model,
        args.max_workers,
    )

    successes = 0
    fallbacks = 0
    errors = 0

    # Token-bucket throttle: at most `rps` requests per second globally.
    _throttle_lock = threading.Lock()
    _throttle_next_allowed: list[float] = [0.0]  # mutable cell for closure

    def _throttle() -> None:
        if args.rps <= 0:
            return
        min_interval = 1.0 / args.rps
        with _throttle_lock:
            now = time.monotonic()
            wait = _throttle_next_allowed[0] - now
            if wait > 0:
                time.sleep(wait)
            _throttle_next_allowed[0] = time.monotonic() + min_interval

    def _judge_one(payload):
        inst, pred = payload
        iid = inst["instance_id"]
        try:
            _throttle()
            result = judge_patches(
                instance=inst,
                prediction_patch=pred.get("model_patch", "") or "",
                model=args.model,
            )
            path = write_sidecar(str(out_dir), iid, result)
            return iid, result, path, None
        except Exception as e:  # noqa: BLE001
            return iid, None, None, e

    with ThreadPoolExecutor(max_workers=args.max_workers) as pool:
        futs = [pool.submit(_judge_one, p) for p in targets]
        for fut in as_completed(futs):
            iid, result, path, err = fut.result()
            if err is not None:
                errors += 1
                logger.error("%s: %s", iid, err)
                continue
            if result.rationale.startswith("[fallback]"):
                fallbacks += 1
                logger.warning(
                    "%s: LLM call failed, wrote fallback sidecar (%s). "
                    "Rationale: %s",
                    iid, path, result.rationale,
                )
            else:
                successes += 1
                logger.info("%s -> %s", iid, path)

    logger.info(
        "done: ok=%d fallback=%d error=%d total=%d -> %s",
        successes,
        fallbacks,
        errors,
        len(targets),
        out_dir,
    )
    return 0 if errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
