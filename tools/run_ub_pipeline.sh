#!/usr/bin/env bash
# run_ub_pipeline — end-to-end differential UB testing on a dataset.
#
# Runs the harness twice on the same dataset:
#   1. with the gold patches (--ub_testing), capturing the run_id;
#   2. with the model-under-test predictions (--ub_testing
#      --ub_baseline_run_id=<step1_run_id>), so the final
#      gold.<RUN_ID>.json picks up per-instance regressed/preserved/
#      progressed buckets via tools/diff_ub_reports.
#
# Optional LLM-judge pre-step (--judge=llm): before the two harness
# runs, makes one LLM call per (instance, prediction) pair to pin a
# MIRI command/flag set. Both gold and prediction containers consume
# the same pinned command via --ub_judge_artifacts_dir, so the diff
# stays meaningful.
#
# Usage:
#   tools/run_ub_pipeline.sh \
#       --dataset path/to/selected_65.jsonl \
#       --predictions path/to/model_under_test_preds.jsonl \
#       --gold-tag <some-label>       # default: gold_$(date)
#       --patch-tag <some-label>      # default: patch_$(date)
#       --max-workers 4               # default: 4
#       --timeout 7200                # default: 7200
#       [--judge naive|llm]           # default: naive
#       [--judge-model gpt-...]       # default from llm_judge.DEFAULT_MODEL
#       [--judge-artifacts <dir>]     # default: logs/ub_judge/$(date)
#       [--judge-rps 0.5]             # max LLM requests/sec (default: 0.5)
#       [--reuse-judge]               # don't re-run LLM if artifact exists
#       [--reuse-gold <existing_gold_run_id>]   # skip step 1 if you've run gold before
#
# Output:
#   gold.<patch_tag>.json — the patch-run summary, with ub_per_instance
#                          and ub_patch_regressed_ids embedded.
#   stdout — quick headline (resolved / regressed / errored counts).

set -euo pipefail

DATASET=""
PREDICTIONS=""
GOLD_TAG=""
PATCH_TAG=""
MAX_WORKERS=1
TIMEOUT=7200
REUSE_GOLD=""
JUDGE="naive"
JUDGE_MODEL=""
JUDGE_ARTIFACTS=""
JUDGE_RPS="5"
REUSE_JUDGE=false

usage() { sed -n '2,/^$/p' "$0" | sed 's/^# \?//'; exit 1; }

while [[ $# -gt 0 ]]; do
    case "$1" in
        --dataset)         DATASET="$2";         shift 2 ;;
        --predictions)     PREDICTIONS="$2";     shift 2 ;;
        --gold-tag)        GOLD_TAG="$2";        shift 2 ;;
        --patch-tag)       PATCH_TAG="$2";       shift 2 ;;
        --max-workers)     MAX_WORKERS="$2";     shift 2 ;;
        --timeout)         TIMEOUT="$2";         shift 2 ;;
        --reuse-gold)      REUSE_GOLD="$2";      shift 2 ;;
        --judge)           JUDGE="$2";           shift 2 ;;
        --judge-model)     JUDGE_MODEL="$2";     shift 2 ;;
        --judge-artifacts) JUDGE_ARTIFACTS="$2"; shift 2 ;;
        --judge-rps)       JUDGE_RPS="$2";       shift 2 ;;
        --reuse-judge)     REUSE_JUDGE=true;     shift   ;;
        -h|--help)         usage ;;
        *) echo "unknown arg: $1" >&2; usage ;;
    esac
done

[[ -z "$DATASET"     ]] && { echo "--dataset is required" >&2; usage; }
[[ -z "$PREDICTIONS" ]] && { echo "--predictions is required" >&2; usage; }
if [[ "$JUDGE" != "naive" && "$JUDGE" != "llm" ]]; then
    echo "--judge must be 'naive' or 'llm' (got: $JUDGE)" >&2; exit 1
fi

ts=$(date +%Y%m%d_%H%M%S)
[[ -z "$GOLD_TAG"  ]] && GOLD_TAG="gold_${ts}"
[[ -z "$PATCH_TAG" ]] && PATCH_TAG="patch_${ts}"

# Pick a Docker-group wrapper if we don't already have permissions.
_docker_group_prefix=""
if ! docker ps >/dev/null 2>&1 && command -v sg >/dev/null && getent group docker >/dev/null; then
    _docker_group_prefix="sg docker -c"
fi

_run_evaluation() {
    # Pass args through as an array so empty values (like --namespace '')
    # survive without being collapsed by the shell. Using `eval` here
    # word-splits the joined string and silently drops empty tokens —
    # which manifested as `argument -n/--namespace: expected one argument`
    # at the harness CLI.
    if [[ -n "$_docker_group_prefix" ]]; then
        # `sg` runs its argument as a single shell command string, so we
        # have to printf-quote each arg back to a safe shell literal.
        local quoted
        quoted=$(printf '%q ' python -m swebench.harness.run_evaluation "$@")
        sg docker -c "$quoted"
    else
        python -m swebench.harness.run_evaluation "$@"
    fi
}

# Optional step 0: LLM judge precompute. One LLM call per (instance,
# prediction) pair; writes <judge_artifacts>/<instance_id>.json. Both
# the gold and patch harness runs below read from this dir so they
# share the same MIRI command per instance.
JUDGE_EXTRA_FLAGS=()
if [[ "$JUDGE" == "llm" ]]; then
    if [[ -z "$JUDGE_ARTIFACTS" ]]; then
        JUDGE_ARTIFACTS="logs/ub_judge/${ts}"
    fi
    echo "[ub-pipeline] step 0/2: LLM judge precompute -> ${JUDGE_ARTIFACTS}"
    JUDGE_ARGS=(
        --dataset "$DATASET"
        --predictions "$PREDICTIONS"
        --out_dir "$JUDGE_ARTIFACTS"
        --max_workers "$MAX_WORKERS"
    )
    [[ -n "$JUDGE_MODEL" ]] && JUDGE_ARGS+=(--model "$JUDGE_MODEL")
    [[ -n "$JUDGE_RPS"   ]] && JUDGE_ARGS+=(--rps "$JUDGE_RPS")
    $REUSE_JUDGE         && JUDGE_ARGS+=(--skip_existing)
    python -m tools.precompute_ub_judge "${JUDGE_ARGS[@]}"
    JUDGE_EXTRA_FLAGS=(--ub_judge llm --ub_judge_artifacts_dir "$JUDGE_ARTIFACTS")
fi

# Step 1: gold patches under --ub_testing (skip if --reuse-gold provided).
if [[ -z "$REUSE_GOLD" ]]; then
    echo "[ub-pipeline] step 1/2: running GOLD with --ub_testing  (run_id=${GOLD_TAG})"
    # Build a gold-predictions file from the dataset's patch field.
    # Accepts either 'patch' (canonical SWE-bench) or 'model_patch'.
    GOLD_PREDS=$(mktemp -t ub_gold_preds.XXXXXX.jsonl)
    python3 - "$DATASET" "$GOLD_PREDS" <<'PY'
import json, sys
src, dst = sys.argv[1], sys.argv[2]
with open(src) as f_in, open(dst, "w") as f_out:
    for line in f_in:
        if not line.strip(): continue
        d = json.loads(line)
        patch = d.get("patch") or d.get("model_patch") or ""
        if not patch:
            print(f"WARNING: {d.get('instance_id')} has no patch/model_patch field", file=sys.stderr)
        f_out.write(json.dumps({
            "instance_id": d["instance_id"],
            "model_name_or_path": "gold",
            "model_patch": patch,
        }) + "\n")
print(f"wrote {dst}", file=sys.stderr)
PY
    _run_evaluation \
        --predictions_path "$GOLD_PREDS" \
        --dataset_name "$DATASET" \
        --run_id "$GOLD_TAG" \
        --max_workers "$MAX_WORKERS" \
        --cache_level env \
        --namespace "" \
        --ub_testing true \
        "${JUDGE_EXTRA_FLAGS[@]}" \
        --timeout "$TIMEOUT"
    GOLD_RUN_ID="$GOLD_TAG"
else
    echo "[ub-pipeline] step 1/2: reusing existing gold run_id=$REUSE_GOLD"
    GOLD_RUN_ID="$REUSE_GOLD"
fi

# Step 2: predicted patches with --ub_baseline_run_id pointing at the gold run.
echo "[ub-pipeline] step 2/2: running PATCH with --ub_testing --ub_baseline_run_id=${GOLD_RUN_ID}  (run_id=${PATCH_TAG})"
_run_evaluation \
    --predictions_path "$PREDICTIONS" \
    --dataset_name "$DATASET" \
    --run_id "$PATCH_TAG" \
    --max_workers "$MAX_WORKERS" \
    --cache_level env \
    --namespace "" \
    --ub_testing true \
    --ub_baseline_run_id "$GOLD_RUN_ID" \
    "${JUDGE_EXTRA_FLAGS[@]}" \
    --timeout "$TIMEOUT"

# Summary
SUMMARY_FILE=$(ls -t *.${PATCH_TAG}.json 2>/dev/null | head -1)
if [[ -n "$SUMMARY_FILE" ]]; then
    echo
    echo "[ub-pipeline] summary: $SUMMARY_FILE"
    python3 - "$SUMMARY_FILE" <<'PY'
import json, sys
with open(sys.argv[1]) as f:
    r = json.load(f)
print(f"  total_instances          {r.get('total_instances')}")
print(f"  resolved_instances       {r.get('resolved_instances')}")
print(f"  unresolved_instances     {r.get('unresolved_instances')}")
print(f"  error_instances          {r.get('error_instances')}")
if "ub_instances_with_diff" in r:
    print(f"  ub_instances_with_diff   {r.get('ub_instances_with_diff')}")
    print(f"  ub_patch_regressed       {r.get('ub_patch_regressed_count')}")
    ids = r.get("ub_patch_regressed_ids", [])
    if ids:
        print(f"  ub regressed ids:")
        for i in ids: print(f"    - {i}")
PY
fi
