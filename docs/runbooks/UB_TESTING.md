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
# fully automatic end-to-end (naive judge, no LLM required)
tools/run_ub_pipeline.sh \
    --dataset selected_65.jsonl \
    --predictions model_under_test_preds.jsonl
```

```bash
# LLM-judge mode (recommended): one LLM call per instance picks
# the MIRI command + flags. Same command flows to both gold and
# prediction containers via a sidecar artifact, so the differential
# stays meaningful.
export OPENAI_API_KEY=sk-...
tools/run_ub_pipeline.sh \
    --dataset_name user/dataset (HF dataset) \
    --predictions model_under_test_preds.jsonl \
    --judge llm \
    --judge-model gpt-4o-mini-2024-07-18 \
    --judge-artifacts logs/ub_judge/2026-05-23
```

The wrapper:
1. **(LLM mode only)** Runs `tools/precompute_ub_judge` to call the LLM
   once per `(instance, prediction)` pair, writing
   `<judge-artifacts>/<instance_id>.json`.
2. Generates a gold-only predictions file from the dataset's `patch` field.
3. Runs the harness with `--ub_testing true` on gold (run id = `gold_<ts>`).
   In LLM mode, also passes `--ub_judge=llm --ub_judge_artifacts_dir=...`
   so the gold container picks up the LLM-pinned MIRI command.
4. Runs the harness with `--ub_testing true --ub_baseline_run_id=<step1 run id>`
   on the model predictions (same `--ub_judge=llm ...` in LLM mode).
5. Prints a one-line summary.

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
      "judge": {"judge_type": "naive", "unsafe": true, "panic": false, "miri_flags": "..."},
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

### 1. Judge (in setup_repo.sh inside the instance image)

Two judge implementations live behind the `--ub_judge` flag:

**Naive judge (`--ub_judge naive`, default).** A Python heredoc walks every
`*.md` file in the repo at base_commit, sets `unsafe_found=true` if any
contains the substring "unsafe", `panic_found=true` for "panic". Writes:

  - `.swebench_docs.txt` — flat list of doc files found
  - `.swebench_docs_unsafe.txt` — `"true"` or `"false"`
  - `.swebench_docs_panic.txt` — `"true"` or `"false"`

**LLM judge (`--ub_judge llm`).** One LLM call per `(instance, prediction)`
pair is made *out of band* by `tools/precompute_ub_judge.py` before any
container runs. The model is asked to pick the MIRI command + flag set
that would best distinguish the two patches. Output is persisted as
`<artifacts-dir>/<instance_id>.json` containing a `JudgeResult` with
fields:

```jsonc
{
  "miri_command": "cargo +nightly miri test -p axum --lib -- routing::tests",
  "miri_flags":   "-Zmiri-strict-provenance -Zmiri-tree-borrows",
  "rationale":    "...",
  "model":        "gpt-4o-mini-2024-07-18",
  "usage":        {...},
  "raw_response": "..."
}
```

`setup_repo` for the instance image then base64-decodes the artifact
into `.swebench_llm_judge.json` inside the testbed. Both gold and
prediction containers read the **same** sidecar (same MIRI command,
same flags), which is what keeps the per-test outcomes diff-able. If
the LLM call fails or the response is malformed, the precompute step
writes a fallback artifact (rationale starts with `[fallback]`) using
`cargo +nightly miri test --no-fail-fast` and no extra flags — the
pipeline carries on without aborting.

The harness validates `--ub_judge=llm` requires `--ub_testing=true` and
a pre-existing `--ub_judge_artifacts_dir`; missing or empty artifact
files for individual instances fall through to the naive path on a
per-instance basis (so partial precompute results still produce a
useful run).

### 2. MIRI flag dispatch (in eval.sh, between START_MIRI_OUTPUT markers)

**Naive judge path.** The eval-script reads the doc-scan verdict files
and assembles `MIRIFLAGS` at runtime:

```bash
DOC_JUDGE_UNSAFE=$(cat .swebench_docs_unsafe.txt)
DOC_JUDGE_PANIC=$(cat .swebench_docs_panic.txt)
__MIRI_FLAGS=""
[ "$DOC_JUDGE_UNSAFE" = "true" ] && __MIRI_FLAGS+=" -Zmiri-strict-provenance -Zmiri-symbolic-alignment-check -Zmiri-tree-borrows"
[ "$DOC_JUDGE_PANIC"  = "true" ] && __MIRI_FLAGS+=" -Zmiri-symbolic-alignment-check"
```

**LLM judge path.** The flags and command are *inlined at codegen
time* — the harness has the sidecar in hand when it builds the
eval-script, so `MIRIFLAGS=<shlex-quoted literal>` and the MIRI
invocation are written directly into the generated bash. This is
intentional: we avoid bash JSON parsing (fragile) and guarantee that
the generated eval-script is byte-identical between the gold and
prediction containers, modulo the patch-application step. The script
emits `LLM_JUDGE_ACTIVE=true` so `get_ub_log_eval` knows which path
ran (and surfaces `judge_type: "llm"` in the report).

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
  - **Re-using LLM judge artifacts:** add `--reuse-judge` to
    `run_ub_pipeline.sh` to skip the LLM precompute for any
    `(instance, prediction)` pair that already has a sidecar in
    `--judge-artifacts`. Cheap way to iterate on the eval pipeline
    without paying for LLM calls again.
  - **Inspecting an LLM judgement:** sidecars are plain JSON. Look at
    `<judge-artifacts>/<instance_id>.json` to see what flags + command
    the model picked and the one-paragraph rationale.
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
  - **LLM-judge codegen path** — sidecar command + flags inlined, dated
    nightly toolchain rewrite still applies, `LLM_JUDGE_ACTIVE=true`
    marker emitted, naive-judge bash logic absent
  - **`get_ub_log_eval` judge_type detection** — `LLM_JUDGE_ACTIVE=true`
    flips `judge.judge_type` to `"llm"`; naive markers leave it `"naive"`

Run with `python -m unittest tests.test_ub_eval_script`.

## Known issues / filterable false signals

  - **Miri-vs-nightly ecosystem drift.** Two distinct forms, both
    auto-mitigated at eval time; if either mitigation kicks in look
    for `MIRI_NIGHTLY_TC=... (fallback)` in the eval log.

    - **Dated cargo can't read the env-time lockfile.** Current stable
      cargo emits `version = 4`; nightlies from <Feb 2025 can't parse
      that. The pre-build probe in `_NIGHTLY_TOOLCHAIN_SETUP` detects
      this with `cargo +$__NIGHTLY_TC tree --quiet` and regenerates
      the lockfile with the dated cargo.

    - **Dated cargo can't parse `edition = "2024"` in transitive
      deps.** Even after lockfile regen, current crates.io
      top-of-tree may pull in deps (getrandom 0.4, time-macros 0.2.27,
      etc.) using edition 2024 — stabilized Rust 1.85, Feb 2025. The
      miri `--no-run` build check captures the failure log; if it
      matches the edition-2024 error signature, we reinstall plain
      `nightly`, regenerate the lockfile with it, and retry the build
      check once. We lose the era-pinning guarantee, but both gold and
      prediction containers run the same fallback toolchain — the
      differential signal still holds, just under a more-modern Miri
      than the original code era.

    If the build still fails after fallback, the per-instance report
    records `miri_invocation_succeeded: False` and the bucketer
    counts the instance as `missing_in_*` (no contribution to
    `patch_fails_correctness`). Cargo.lock pins that *no* current
    toolchain can resolve (e.g. yanked crates) are still in this
    category.
  - **Cargo.lock format drift.** Repos that don't ship Cargo.lock at
    base_commit (axum is one) get a fresh lockfile generated at env
    build time by the env image's *current-stable* cargo. Current
    stable cargo emits `version = 4` lockfiles; the dated nightly we
    resolve from the base commit's date is often older than that
    (e.g. 1.70 from 2023-04-12) and refuses to parse v4. The eval
    script detects this with `cargo +$__NIGHTLY_TC tree --quiet`; on
    failure it drops the env-time lockfile and runs
    `cargo +$__NIGHTLY_TC generate-lockfile`, so miri sees a lockfile
    its cargo can read. Same Cargo.toml on both sides means both
    re-resolve identically — the differential signal survives.
  - **Miri-incompatible tests (FFI / extern statics / unsupported
    operations) — auto-fallback to cargo-careful.** Miri can't shim
    arbitrary FFI; when it hits an unsupported operation (a libc
    function it doesn't model, an extern static like `pidfd_spawnp`,
    a thread API on some platforms) it aborts the interpreter with a
    hard error. `--no-fail-fast` doesn't help: that's cargo-side
    behaviour across multiple test binaries; within a single binary,
    miri's abort takes the whole process down before libtest can
    report later tests. Result: the test_output records one "error"
    line and nothing else, so the per-instance map is degenerate.
    The eval script detects this by counting libtest outcome lines
    in miri's run output; if the count is < 2, it installs
    [cargo-careful](https://github.com/RalfJung/cargo-careful) and
    re-runs the same test scope (same spec filter + same F2P/P2P
    names) under it. cargo-careful builds stdlib with debug-asserts
    and overflow checks, executes tests for real (so FFI works), and
    catches UB that the assertions surface. Its output is libtest
    format so the rust parser picks up per-test verdicts unchanged.
    A `CAREFUL_FALLBACK=true` marker is emitted in the eval log when
    the fallback fires; the `miri_flags` field in the report still
    records what the judge picked even though cargo-careful itself
    doesn't consume MIRIFLAGS.

    Tests that genuinely fail on both gold and patch (whether under
    miri or cargo-careful) land in `both_failed`, not `regressed` —
    so real-world test failures that aren't differential don't
    contribute to `patch_fails_correctness`.
  - **Per-MIRIFLAGS sysroot rebuild.** Each unique flag set rebuilds
    the Miri sysroot on first use, adding ~2 min per instance the
    first time. Subsequent runs of the same flag set on the same
    container reuse the cache. `MIRI_TIMEOUT_SEC` is the per-invocation
    cap, default 3600s.
