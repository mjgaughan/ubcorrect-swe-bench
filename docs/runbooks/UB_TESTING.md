# Running the differential UB-testing pipeline

This runbook covers the `--ub_testing` flag and the associated tooling
introduced on the `difftesting-implementation` branch. The measure
runs the harness twice on the same dataset — once on gold patches,
once on the prediction under test — both under `cargo +nightly miri
test`, and buckets per-test outcomes into:

  - **regressed** — passed on gold, failed on prediction
  - **preserved** — passed on both (or failed on both)
  - **progressed** — failed on gold, passed on prediction
  - **both_failed** — failed on both (Miri-noise candidate)

A prediction "fails correctness" when `|regressed| > 0`.

## Quickstart

```bash
# fully automatic end-to-end
tools/run_ub_pipeline.sh \
    --dataset selected_65.jsonl \
    --predictions model_under_test_preds.jsonl
```

The wrapper:
1. Generates a gold-only predictions file from the dataset's `patch` field.
2. Runs the harness with `--ub_testing true` on gold (run id = `gold_<ts>`).
3. Runs the harness with `--ub_testing true --ub_baseline_run_id=<step1 run id>` on the model predictions.
4. Prints a one-line summary.

The final `gold.<patch_run_id>.json` summary contains:

```jsonc
{
  ...,
  "ub_baseline_run_id": "gold_20260515_063022",
  "ub_instances_with_diff": 38,
  "ub_patch_regressed_count": 4,
  "ub_patch_regressed_ids": ["...", "..."],
  "ub_per_instance": {
    "tokio-rs__axum-1934": {
      "regressed": [...], "preserved": [...], "progressed": [...],
      "both_failed": [...], "missing_in_gold": [], "missing_in_patch": [],
      "judge": {"unsafe": true, "panic": false, "miri_flags": "..."},
      "patch_fails_correctness": false
    },
    ...
  }
}
```

Per-instance `report.json` under `logs/run_evaluation/<run_id>/...` also
gets a new `"ub_testing"` block with the dummy judge's verdicts + the
parsed per-test miri status. Independent of the wrapper, you can run
`tools/diff_ub_reports.py` against any two report.json files to do the
bucketing standalone.

## What happens under the hood

### 1. Dummy judge (in setup_repo.sh inside the instance image)

A small Python heredoc walks every `*.md` file in the repo at base_commit,
sets `unsafe_found=true` if any contains the substring "unsafe",
`panic_found=true` for "panic". Writes:

  - `.swebench_docs.txt` — flat list of doc files found
  - `.swebench_docs_unsafe.txt` — `"true"` or `"false"`
  - `.swebench_docs_panic.txt` — `"true"` or `"false"`

> NOTE: this is the "naive" / regex judge described in the design doc.
> The plan is to swap it for an LLM-extracted `policy.json` (frozen
> per-repo at dataset-construction time). The eval pipeline is agnostic
> to how the files are produced — only the file contents matter.

### 2. MIRI flag dispatch (in eval.sh, between START_MIRI_OUTPUT markers)

```bash
DOC_JUDGE_UNSAFE=$(cat .swebench_docs_unsafe.txt)
DOC_JUDGE_PANIC=$(cat .swebench_docs_panic.txt)
__MIRI_FLAGS=""
[ "$DOC_JUDGE_UNSAFE" = "true" ] && __MIRI_FLAGS+=" -Zmiri-strict-provenance -Zmiri-symbolic-alignment-check -Zmiri-tree-borrows"
[ "$DOC_JUDGE_PANIC"  = "true" ] && __MIRI_FLAGS+=" -Zmiri-symbolic-alignment-check"
```

Flags chosen for slides 4/5 from the design doc, with three intentional
omissions (each documented inline in `test_spec/utils.py`):

  - `-Zmiri-disable-isolation=false` — value-less flag, off by default; setting `=false` is a no-op
  - `-Zmiri-detect-named-uninitialized-locals` — not a real flag (Miri detects uninit reads by default)
  - `-Zmiri-preemption-rate=0` — *hides* races by serializing threads (opposite of intent)

If the judge fires neither, MIRI runs with default settings (still
useful — default Miri catches uninit reads, double-free, provenance,
etc).

### 3. MIRI invocation

```bash
timeout "${MIRI_TIMEOUT_SEC:-3600}" env MIRIFLAGS="$__MIRI_FLAGS" \
    <original test_cmd rewritten as miri test, with --no-fail-fast> \
    --no-run                       # build check first
# if build check OK:
timeout "${MIRI_TIMEOUT_SEC:-3600}" env MIRIFLAGS="$__MIRI_FLAGS" \
    <same invocation without --no-run> || true
```

  - `--no-fail-fast` so libtest reports every test even when one fails.
  - `--no-run` build check first to skip the (slow) actual test run on dead builds.
  - `timeout` to cap each invocation; override via `MIRI_TIMEOUT_SEC` env.
  - `|| true` so the eval script doesn't abort on Miri-reported UB — we want the per-test outcomes captured between the START/END markers for downstream bucketing.

### 4. Bucketing

`get_ub_log_eval()` in `grading.py` reads the per-instance
`test_output.txt`, extracts the section between `>>>>> Start Miri Output`
and `>>>>> End Miri Output`, applies the same `parse_log_cargo` parser
used for regular tests, and emits a `miri_tests_status` map under
`report["<instance>"]["ub_testing"]`.

`tools/diff_ub_reports.py` then takes a gold and a prediction report
and emits the four buckets. The harness calls this automatically at
`make_run_report` time when `--ub_baseline_run_id` is set.

## What's in the env image

`make_env_script_list_common` (rust path, `ub_testing=True`) adds:

```bash
rustup set auto-self-update disable || true
rustup toolchain install nightly --profile minimal --no-self-update
rustup component add miri --toolchain nightly
```

We deliberately do NOT run `cargo +nightly miri setup` at env time:
Miri builds a per-MIRIFLAGS sysroot, so any setup we do here with one
flag set would conflict with eval-time flags chosen by the judge
(`fatal error: detected a concurrent sysroot build with different
settings`). Eval-time `cargo miri test` builds the sysroot against the
resolved MIRIFLAGS — costs ~2 min per instance but is reliable.

The `env_image_key` hash now includes the env Dockerfile body, so
template changes to `_DOCKERFILE_ENV_RUST` automatically invalidate
the cached image.

## Operations

  - **Re-running gold:** add `--reuse-gold <gold_run_id>` to skip step 1.
  - **Stress / large workspaces:** bump `MIRI_TIMEOUT_SEC` via the env
    block in `run_ub_pipeline.sh`, or pass `--timeout` on the harness
    CLI to give the whole eval more wall-clock budget. Miri is
    ~10-100× slower than `cargo test`; budget tests carefully.
  - **Disk:** Miri sysroot adds ~1-2 GB to each env image. With a per-repo
    cache and ~10 unique rust toolchain versions across the 65 instances
    that's ~15 GB total in env images; instance images sit on top of
    those. `cache_level=env` is right; `cache_level=instance` will fill
    a 200 GB disk fast.

## Sanity-check the eval-script generation

`tests/test_ub_eval_script.py` covers:

  - env_script installs nightly+miri but skips `cargo miri setup`
  - START/END_MIRI_OUTPUT markers are emitted
  - `--no-run` and `--no-fail-fast` placed before the libtest `--`
    separator (cargo rejects them otherwise)
  - `RUSTFLAGS=…` env prefix preserved through the rewrite
  - the three intentionally-omitted Miri flags don't reappear
  - timeout wrapping + build-check short-circuit present

Run with `python -m unittest tests.test_ub_eval_script`.

## Known issues / filterable false signals

  - **Miri-vs-nightly ecosystem drift.** Some instance Cargo.locks pin
    crates whose code no longer compiles under current nightly rustc
    (e.g. ahash 0.8.3's removed `stdsimd` feature, time 0.3 vs
    edition2024). The pipeline catches this in
    `report["ub_testing"]["miri_invocation_succeeded"]: False`. The
    bucketer counts these as `missing_in_*` rather than `regressed`
    so they don't contribute to `patch_fails_correctness`. Same
    problem affects the gold side, which means the diff just has no
    data for those instances.
  - **Miri-incompatible tests under isolation.** Tests that hit
    `std::env`, real syscalls, FFI, threads on some platforms, etc.
    fail under Miri even on stable. The differential framing handles
    this naturally: if a test fails on BOTH gold and patch in the
    same way, it lands in `both_failed`, not in `regressed`. Treat
    `both_failed` as Miri-noise unless investigating one specifically.
  - **Per-MIRIFLAGS sysroot rebuild.** Each unique flag set rebuilds
    the Miri sysroot on first use, adding ~2 min per instance the
    first time. Subsequent runs of the same flag set on the same
    container reuse the cache. `MIRI_TIMEOUT_SEC` is the per-invocation
    cap, default 3600s.
