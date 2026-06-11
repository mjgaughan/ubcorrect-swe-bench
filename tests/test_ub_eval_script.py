"""Tests for the ub_testing eval-script generation (`make_miri_eval_block`).

These exist primarily to catch the kinds of bugs we hit during the
initial smoke runs:
  - `--no-run` placed after `--` (cargo rejects)
  - `--no-fail-fast` missing from miri invocation
  - hand-tuned spec scope (e.g. `--package axum --lib ...`) preserved
    through the miri rewrite
  - env_script_list does not include `cargo miri setup` (we explicitly
    don't; eval-time builds the sysroot against resolved MIRIFLAGS)
"""

import unittest

from swebench.harness.test_spec.test_spec import make_test_spec
from swebench.harness.test_spec.utils import make_miri_eval_block


def _spec(instance, *, ub_testing=False):
    return make_test_spec(
        instance, namespace="", benchmark="rust-swe-bench", ub_testing=ub_testing
    )


def _flatten(block_lines):
    """`make_miri_eval_block` returns the judge_script as a single
    multi-line string within the list. Flatten so per-line assertions work."""
    out = []
    for entry in block_lines:
        out.extend(entry.split("\n"))
    return out


def _stub_axum():
    """Stub instance — exercises a hand-tuned spec (AXUM_SPECS PR 1934)."""
    return {
        "instance_id": "tokio-rs__axum-1934",
        "repo": "tokio-rs/axum",
        "base_commit": "377d73a55ba7bdbb1a47084c684fb1334b200f1b",
        "version": "0.6",
        "patch": "",
        "test_patch": "",
        "FAIL_TO_PASS": "[]",
        "PASS_TO_PASS": "[]",
    }


def _stub_generic():
    """Stub instance — exercises the SPECS_RUSTBENCH_GENERIC None fallback."""
    return {
        "instance_id": "tokio-rs__bytes-721",
        "repo": "tokio-rs/bytes",
        "base_commit": "0000000000000000000000000000000000000000",
        "version": "1.0",
        "patch": "",
        "test_patch": "",
        "FAIL_TO_PASS": "[]",
        "PASS_TO_PASS": "[]",
    }


class TestUbEvalScript(unittest.TestCase):
    # --- env_script -------------------------------------------------------

    def test_env_script_no_miri_setup(self):
        """env_script_list installs nightly+miri but does NOT pre-setup,
        because the sysroot is per-MIRIFLAGS and would conflict at eval time."""
        spec = _spec(_stub_axum(), ub_testing=True)
        env = "\n".join(spec.env_script_list)
        self.assertIn("rustup toolchain install nightly", env)
        self.assertIn("rustup component add miri --toolchain nightly", env)
        self.assertNotIn("cargo +nightly miri setup", env)

    def test_env_script_unchanged_when_ub_testing_off(self):
        spec = _spec(_stub_axum(), ub_testing=False)
        env = "\n".join(spec.env_script_list)
        self.assertNotIn("rustup", env)
        self.assertNotIn("miri", env)

    # --- eval_script: bracketing + judge ---------------------------------

    def test_eval_script_has_miri_and_judge_markers(self):
        spec = _spec(_stub_axum(), ub_testing=True)
        eval_lines = spec.eval_script_list
        # markers are emitted by the bash `:` no-op trick
        self.assertTrue(any("Start Doc Judge" in l for l in eval_lines))
        self.assertTrue(any("End Doc Judge" in l for l in eval_lines))
        self.assertTrue(any("Start Miri Output" in l for l in eval_lines))
        self.assertTrue(any("End Miri Output" in l for l in eval_lines))

    def test_eval_script_no_miri_when_off(self):
        spec = _spec(_stub_axum(), ub_testing=False)
        eval_lines = spec.eval_script_list
        self.assertFalse(any("Miri" in l or "miri" in l for l in eval_lines))

    # --- miri invocation argument ordering -------------------------------

    def test_no_run_before_double_dash(self):
        """Regression: previously `--no-run` was appended AFTER `--`
        which cargo treats as a test-binary arg and rejects."""
        cmd = make_miri_eval_block(
            ["RUSTFLAGS=-Awarnings cargo test --package axum --lib --no-fail-fast -- routing::tests::fallback"]
        )
        for line in _flatten(cmd):
            if "--no-run" in line and "miri test" in line:
                idx_no_run = line.index("--no-run")
                idx_double_dash = line.index(" -- ")
                self.assertLess(
                    idx_no_run, idx_double_dash,
                    f"--no-run must precede `--`, got: {line!r}",
                )
                return
        self.fail("no miri build-check line containing --no-run found")

    def test_no_fail_fast_after_double_dash(self):
        """--no-fail-fast must be a libtest flag (after `--`) for `cargo miri test`,
        not a cargo flag — miri passes it to the test harness, not to cargo."""
        cmd = make_miri_eval_block(
            ["cargo test --package axum --lib -- routing::tests::fallback"],
            base_commit=_STUB_COMMIT,
        )
        for line in _flatten(cmd):
            if "--no-fail-fast" in line and "miri test" in line and "--no-run" not in line:
                idx_nff = line.index("--no-fail-fast")
                idx_dd = line.index(" -- ")
                self.assertGreater(idx_nff, idx_dd, f"--no-fail-fast must follow `--`, got: {line!r}")
                return
        self.fail("no miri test line containing --no-fail-fast found")

    def test_rustflags_env_prefix_preserved(self):
        """When the base test_cmd has a `RUSTFLAGS=-Awarnings ` prefix,
        the rewritten miri command keeps it (toolchain is the $__NIGHTLY_TC var)."""
        cmd = make_miri_eval_block(["RUSTFLAGS=-Awarnings cargo test --package axum --lib"])
        joined = "\n".join(cmd)
        self.assertIn("RUSTFLAGS=-Awarnings cargo +$__NIGHTLY_TC miri test", joined)

    def test_workspace_test_cmd_picks_up_miri(self):
        """Generic spec's `cargo test --workspace --all-targets --no-fail-fast`
        gets rewritten to use `cargo +$__NIGHTLY_TC miri test` (dated nightly)."""
        cmd = make_miri_eval_block(
            ["cargo test --workspace --all-targets --no-fail-fast"]
        )
        joined = "\n".join(cmd)
        self.assertIn("cargo +$__NIGHTLY_TC miri test --workspace --all-targets", joined)

    # --- miri flag selection logic --------------------------------------

    def test_judge_flag_dispatch_bash_logic(self):
        """The script must look at .swebench_docs_unsafe.txt and
        .swebench_docs_panic.txt and assemble MIRIFLAGS accordingly."""
        cmd = make_miri_eval_block(["cargo test"])
        joined = "\n".join(cmd)
        self.assertIn("DOC_JUDGE_UNSAFE", joined)
        self.assertIn("DOC_JUDGE_PANIC", joined)
        self.assertIn(".swebench_docs_unsafe.txt", joined)
        self.assertIn(".swebench_docs_panic.txt", joined)
        self.assertIn("-Zmiri-strict-provenance", joined)   # safety set
        self.assertIn("-Zmiri-tree-borrows", joined)        # safety set

    def test_dropped_flags_absent(self):
        """Slide 4/5 listed two flags that don't do what they claim.
        They MUST NOT appear in the script. (A third — the value-less
        `disable-isolation=false` — is no longer relevant since we use
        `disable-isolation` itself as a baseline flag.)"""
        cmd = make_miri_eval_block(["cargo test"])
        joined = "\n".join(cmd)
        # not a real flag at all
        self.assertNotIn("-Zmiri-detect-named-uninitialized-locals", joined)
        # this *hides* races (serializes threads), opposite of intent
        self.assertNotIn("-Zmiri-preemption-rate=0", joined)
        # this is the value-less variant — never legal
        self.assertNotIn("-Zmiri-disable-isolation=false", joined)

    def test_baseline_disable_isolation_always_present_naive(self):
        """Regression: without -Zmiri-disable-isolation, miri aborts on
        the first syscall (mkdir, env_var, etc.) and we get 0 parsed
        tests. The baseline MUST emit it on every naive run, regardless
        of the judge verdict."""
        cmd = make_miri_eval_block(["cargo test"])
        joined = "\n".join(cmd)
        self.assertIn("-Zmiri-disable-isolation", joined)
        # Specifically: it should be in the __MIRI_FLAGS init line so
        # it applies even when neither the unsafe nor panic branch fires.
        baseline_init = [
            l for l in joined.split("\n")
            if l.startswith('__MIRI_FLAGS=') and "disable-isolation" in l
        ]
        self.assertTrue(
            baseline_init,
            f"expected __MIRI_FLAGS init line to include disable-isolation, joined:\n{joined}",
        )

    # --- cargo-careful fallback ----------------------------------------

    def test_careful_fallback_block_present(self):
        """The miri eval block must include a guarded cargo-careful
        fallback that fires when miri produced <2 parseable test
        outcomes. miri aborts on the first unsupported operation
        (FFI, extern static, etc.); without the fallback the per-test
        bucket is empty even though the patch did something testable.
        """
        cmd = make_miri_eval_block(["cargo test --no-fail-fast"])
        joined = "\n".join(cmd)
        # The trigger var, the fallback marker, and the cargo-careful
        # binary install must all appear.
        self.assertIn("MIRI_OUTCOME_COUNT=", joined)
        self.assertIn("CAREFUL_FALLBACK=true", joined)
        self.assertIn("cargo +nightly install cargo-careful", joined)
        self.assertIn("cargo-careful", joined)

    def test_careful_uses_same_scope_as_miri(self):
        """cargo-careful must run the SAME test scope as miri so the
        differential is meaningful. Concretely the careful invocation
        is the miri one with `miri test` rewritten to `careful test`,
        same filter + same F2P/P2P names."""
        cmd = make_miri_eval_block(
            ["cargo test --no-fail-fast shell::env"]
        )
        joined = "\n".join(cmd)
        # The careful invocation must keep the spec filter.
        careful_lines = [
            l for l in joined.split("\n")
            if "careful test" in l and "timeout" in l
        ]
        self.assertTrue(
            careful_lines,
            f"expected at least one cargo-careful test line, got:\n{joined}",
        )
        for line in careful_lines:
            self.assertIn("shell::env", line, f"careful line lost the spec scope: {line!r}")
            self.assertIn("cargo +nightly careful test", line)
            # And it MUST NOT contain "miri test" — that would mean
            # the rewrite missed.
            self.assertNotIn(" miri test", line)

    def test_careful_only_fires_when_miri_outcomes_below_threshold(self):
        """The cargo-careful invocation must be guarded by the
        MIRI_OUTCOME_COUNT < 2 condition. If miri ran cleanly we don't
        want to double-execute."""
        cmd = make_miri_eval_block(["cargo test"])
        flat = []
        for entry in cmd:
            flat.extend(entry.split("\n"))
        # Find the careful-test invocation line and the surrounding `if` guard
        for i, line in enumerate(flat):
            if "careful test" in line and "timeout" in line:
                # Walk back to find the nearest `if [ ... __MIRI_OUTCOMES ...]; then`
                guard_seen = False
                for back in flat[max(0, i - 30):i]:
                    if "__MIRI_OUTCOMES" in back and " -lt 2" in back:
                        guard_seen = True
                        break
                self.assertTrue(
                    guard_seen,
                    f"careful test line at index {i} not under MIRI_OUTCOMES<2 guard:\n"
                    + "\n".join(flat[max(0, i - 10):i + 2]),
                )
                return
        self.fail("no `cargo +TC careful test` invocation found")

    # --- timeout + build-check short-circuit ----------------------------

    def test_timeout_wrapping(self):
        cmd = make_miri_eval_block(["cargo test"])
        joined = "\n".join(cmd)
        self.assertIn('MIRI_TIMEOUT_SEC', joined)
        self.assertIn('timeout "${MIRI_TIMEOUT_SEC}"', joined)

    def test_build_check_then_run(self):
        cmd = make_miri_eval_block(["cargo test --workspace"])
        flat = _flatten(cmd)
        # Build-check uses --no-run; run line does not. After the
        # edition-2024 fallback was added there are exactly two
        # build-check lines (initial + retry-with-plain-nightly) and
        # exactly one run line.
        no_run_lines = [l for l in flat if "--no-run" in l and "miri test" in l]
        run_lines = [l for l in flat if "miri test" in l and "--no-run" not in l and "timeout" in l]
        self.assertEqual(len(no_run_lines), 2, f"expected initial + retry build-check, got {no_run_lines}")
        self.assertGreaterEqual(len(run_lines), 1, "expected at least one real-run line")

    # --- dated nightly toolchain resolution --------------------------------

    def test_dated_nightly_resolution(self):
        """eval block resolves nightly toolchain from the base commit's date
        and falls back to plain `nightly` if the dated channel is unavailable."""
        cmd = make_miri_eval_block(["cargo test"])
        joined = "\n".join(cmd)
        # Must derive the date from the already-cloned repo, not a network call.
        self.assertIn("git log -1 --format=%cd --date=format:%Y-%m-%d", joined)
        # Must try to install the dated toolchain.
        self.assertIn('__NIGHTLY_TC="nightly-$__COMMIT_DATE"', joined)
        self.assertIn("rustup toolchain install", joined)
        # Must fall back to plain nightly on failure.
        self.assertIn('__NIGHTLY_TC="nightly"', joined)
        # Cargo invocations must use the shell variable, not a hardcoded channel.
        self.assertIn("cargo +$__NIGHTLY_TC miri test", joined)
        self.assertNotIn("cargo +nightly miri test", joined)
        # Must emit the resolved toolchain name for audit logging.
        self.assertIn("MIRI_NIGHTLY_TC=", joined)


# ----------------------------------------------------------------------
# LLM-judge codegen tests
#
# These tests assert on the structure of `_make_miri_eval_block_llm`'s
# output — when a per-instance JudgeResult is provided, the block
# inlines the LLM-pinned MIRI command + flags rather than consulting
# the naive .swebench_docs_*.txt files. The cross-container differential
# only stays meaningful if the same command runs on both sides; tests
# below pin that contract.

class TestUbEvalScriptLlmJudge(unittest.TestCase):
    def _judge_json(self, **overrides):
        from swebench.harness.test_spec.llm_judge import JudgeResult
        defaults = {
            "miri_command": "cargo +nightly miri test -p axum --lib -- routing::tests",
            "miri_flags":   "-Zmiri-strict-provenance -Zmiri-tree-borrows",
            "rationale":    "test rationale",
            "model":        "gpt-4o-mini-2024-07-18",
            "usage":        {},
            "raw_response": None,
        }
        defaults.update(overrides)
        return JudgeResult(**defaults).to_json()

    def test_llm_path_uses_spec_test_cmd_not_llm_command(self):
        """The MIRI cargo invocation comes from the spec's test_cmd
        (the value passed in as test_commands), NOT from the LLM's
        emitted miri_command. The LLM only contributes flags."""
        cmd = make_miri_eval_block(
            # Simulates what get_test_cmds returns for rustbench-12901:
            # the spec's test_cmd is the only source of truth for which
            # tests miri should run.
            ["cargo test --no-fail-fast shell::env"],
            llm_judge_json=self._judge_json(
                # LLM hallucinates a different scope — this MUST NOT
                # be the command that ends up running.
                miri_command="cargo +nightly miri test -p nu-command --no-fail-fast"
            ),
        )
        joined = "\n".join(cmd)
        # Spec-derived invocation must be present
        self.assertIn("cargo +$__NIGHTLY_TC miri test --no-fail-fast", joined)
        self.assertIn("shell::env", joined)
        # LLM-emitted scope must NOT leak into the eval-script bash
        # (it may appear inside the cat'd sidecar JSON, which is fine —
        # we check the actual cargo invocation lines instead).
        for line in joined.splitlines():
            if "miri test" in line and "timeout" in line:
                # The cargo line. Must come from the spec, not the LLM.
                self.assertNotIn(" -p nu-command", line, f"LLM scope leaked: {line!r}")

    def test_llm_path_inlines_flags(self):
        cmd = make_miri_eval_block(
            ["cargo test"],
            llm_judge_json=self._judge_json(),
        )
        joined = "\n".join(cmd)
        # MIRI_FLAGS_RESOLVED is the grading marker — must be there.
        self.assertIn("MIRI_FLAGS_RESOLVED=", joined)
        self.assertIn("-Zmiri-strict-provenance", joined)
        self.assertIn("-Zmiri-tree-borrows", joined)

    def test_llm_path_emits_active_marker(self):
        """grading.get_ub_log_eval branches on LLM_JUDGE_ACTIVE=true."""
        cmd = make_miri_eval_block(
            ["cargo test"],
            llm_judge_json=self._judge_json(),
        )
        joined = "\n".join(cmd)
        self.assertIn("LLM_JUDGE_ACTIVE=true", joined)
        # naive-path markers must NOT fire in the llm path
        self.assertNotIn("DOC_JUDGE_UNSAFE=", joined)
        self.assertNotIn(".swebench_docs_unsafe.txt", joined)

    def test_llm_path_keeps_no_fail_fast_and_no_run(self):
        """--no-run must precede `--` (cargo flag); --no-fail-fast must
        follow `--` (libtest flag, passed to the test harness)."""
        cmd = make_miri_eval_block(
            ["cargo test --package axum --lib -- routing"],
            base_commit=_STUB_COMMIT,
            llm_judge_json=self._judge_json(),
        )
        flat = _flatten(cmd)
        no_run_lines = [
            l for l in flat
            if "--no-run" in l and "miri test" in l
        ]
        run_lines = [
            l for l in flat
            if "miri test" in l and "--no-run" not in l and "timeout" in l
        ]
        # After the edition-2024 fallback was added there are two
        # --no-run lines (initial + retry); still one real run line.
        self.assertEqual(len(no_run_lines), 2)
        self.assertGreaterEqual(len(run_lines), 1)
        for line in no_run_lines + run_lines:
            idx_dd = line.find(" -- ")
            if "--no-run" in line:
                self.assertLess(line.index("--no-run"), idx_dd)
            # --no-fail-fast is a libtest flag — must come after `--`
            self.assertGreater(line.index("--no-fail-fast"), idx_dd)

    def test_llm_path_rewrites_spec_cmd_to_dated_nightly(self):
        """Spec's bare `cargo test` is rewritten to `cargo +$__NIGHTLY_TC
        miri test`, exactly like the naive path."""
        cmd = make_miri_eval_block(
            ["cargo test --workspace --all-targets --no-fail-fast"],
            llm_judge_json=self._judge_json(),
        )
        joined = "\n".join(cmd)
        self.assertIn(
            "cargo +$__NIGHTLY_TC miri test --workspace --all-targets",
            joined,
        )

    def test_llm_path_escapes_flags_safely(self):
        """The LLM may emit flag strings containing single quotes or
        spaces; the codegen must shlex-quote them so bash receives a
        single token."""
        cmd = make_miri_eval_block(
            ["cargo test"],
            llm_judge_json=self._judge_json(
                miri_flags="-Zmiri-seed=0 -Zmiri-strict-provenance"
            ),
        )
        joined = "\n".join(cmd)
        # The flags must reach a single MIRIFLAGS assignment intact;
        # don't have them split across multiple env entries.
        self.assertIn("-Zmiri-seed=0 -Zmiri-strict-provenance", joined)

    def test_llm_path_prepends_disable_isolation(self):
        """The baseline `-Zmiri-disable-isolation` must apply on the
        LLM path even if the LLM didn't pick it. Without it miri
        aborts on the first FS/env syscall and we get 0 parsed tests."""
        cmd = make_miri_eval_block(
            ["cargo test test_env --no-fail-fast"],
            llm_judge_json=self._judge_json(
                # LLM picked safety flags only — NO disable-isolation
                miri_flags="-Zmiri-strict-provenance -Zmiri-tree-borrows"
            ),
        )
        joined = "\n".join(cmd)
        self.assertIn("-Zmiri-disable-isolation", joined)
        # Both LLM-picked flags must survive too
        self.assertIn("-Zmiri-strict-provenance", joined)
        self.assertIn("-Zmiri-tree-borrows", joined)

    def test_llm_path_dedupes_baseline_when_llm_repeats_it(self):
        """If the LLM also picks -Zmiri-disable-isolation, the final
        flag string must NOT contain it twice — duplicate `-Z` flags
        confuse rustc/miri arg parsing."""
        cmd = make_miri_eval_block(
            ["cargo test"],
            llm_judge_json=self._judge_json(
                miri_flags="-Zmiri-disable-isolation -Zmiri-strict-provenance"
            ),
        )
        joined = "\n".join(cmd)
        # Count occurrences in the MIRI_FLAGS_RESOLVED= line specifically
        resolved_lines = [
            l for l in joined.split("\n") if "MIRI_FLAGS_RESOLVED=" in l
        ]
        self.assertTrue(resolved_lines, "expected MIRI_FLAGS_RESOLVED line")
        for line in resolved_lines:
            self.assertEqual(
                line.count("-Zmiri-disable-isolation"), 1,
                f"baseline flag duplicated in: {line!r}",
            )


# ----------------------------------------------------------------------
# grading.get_ub_log_eval — LLM_JUDGE_ACTIVE marker handling

class TestUbLogEvalLlmMarker(unittest.TestCase):
    def _write_log(self, body: str) -> str:
        import tempfile
        f = tempfile.NamedTemporaryFile(
            mode="w", suffix=".log", delete=False
        )
        f.write(body)
        f.close()
        return f.name

    def _fake_spec(self):
        # grading.get_ub_log_eval only reads .repo for the parser lookup
        # — a stub object with that attribute is sufficient.
        class _S:
            repo = "tokio-rs/axum"
            instance_id = "tokio-rs__axum-1934"
            FAIL_TO_PASS: list = []
            PASS_TO_PASS: list = []
        return _S()

    def test_careful_fallback_output_is_parsed_when_in_miri_block(self):
        """When the cargo-careful fallback fires, its libtest output
        appears inside the START/END_MIRI_OUTPUT markers (alongside the
        CAREFUL_FALLBACK=true marker). The existing rust log parser
        must pick up its per-test outcomes since it's plain libtest
        format — no special-case needed."""
        from swebench.harness.grading import get_ub_log_eval
        from swebench.harness.constants import (
            START_MIRI_OUTPUT, END_MIRI_OUTPUT,
        )
        log_body = "\n".join([
            f": '{START_MIRI_OUTPUT}'",
            "LLM_JUDGE_ACTIVE=true",
            'MIRI_FLAGS_RESOLVED="-Zmiri-strict-provenance"',
            # Miri produced one error then aborted (real-world shape):
            "test test_env::test_change_directory ... error: unsupported operation",
            "MIRI_OUTCOME_COUNT=1",
            "[miri] only 1 outcome(s) parsed; falling back to cargo-careful",
            "CAREFUL_FALLBACK=true",
            "[careful] running tests via cargo-careful",
            # cargo-careful output: real libtest, real test names, real verdicts
            "running 3 tests",
            "test test_env::test_change_directory ... ok",
            "test test_env::test_env_help ... ok",
            "test test_env::test_env_version ... FAILED",
            "test result: FAILED. 2 passed; 1 failed",
            f": '{END_MIRI_OUTPUT}'",
        ])
        log_path = self._write_log(log_body)
        result = get_ub_log_eval(self._fake_spec(), log_path)
        self.assertIsNotNone(result)
        ts = result["miri_tests_status"]
        # The careful run's outcomes must be picked up. The miri-aborted
        # test_change_directory got two verdicts (error then ok); we
        # accept either — what matters is that the OTHER tests are
        # present.
        self.assertIn("test_env::test_env_help", ts)
        self.assertIn("test_env::test_env_version", ts)
        # invocation_succeeded should be True now since we have parsed results.
        self.assertTrue(result["miri_invocation_succeeded"])

    def test_llm_marker_sets_judge_type(self):
        from swebench.harness.grading import get_ub_log_eval
        from swebench.harness.constants import (
            START_MIRI_OUTPUT, END_MIRI_OUTPUT,
        )
        log_body = "\n".join([
            "noise above",
            f": '{START_MIRI_OUTPUT}'",
            "LLM_JUDGE_ACTIVE=true",
            'MIRI_FLAGS_RESOLVED="-Zmiri-strict-provenance"',
            "test result: ok. 0 passed; 0 failed",
            f": '{END_MIRI_OUTPUT}'",
            "noise below",
        ])
        log_path = self._write_log(log_body)
        result = get_ub_log_eval(self._fake_spec(), log_path)
        self.assertIsNotNone(result)
        self.assertEqual(result["judge"]["judge_type"], "llm")
        self.assertEqual(
            result["judge"]["miri_flags"], "-Zmiri-strict-provenance"
        )
        # llm path doesn't emit unsafe/panic verdicts.
        self.assertFalse(result["judge"]["unsafe"])
        self.assertFalse(result["judge"]["panic"])

    def test_naive_marker_keeps_judge_type_naive(self):
        from swebench.harness.grading import get_ub_log_eval
        from swebench.harness.constants import (
            DOC_JUDGE_PANIC_KEY, DOC_JUDGE_UNSAFE_KEY,
            START_MIRI_OUTPUT, END_MIRI_OUTPUT,
        )
        log_body = "\n".join([
            f": '{START_MIRI_OUTPUT}'",
            f"{DOC_JUDGE_UNSAFE_KEY}=true",
            f"{DOC_JUDGE_PANIC_KEY}=false",
            'MIRI_FLAGS_RESOLVED=" -Zmiri-strict-provenance -Zmiri-tree-borrows"',
            "test result: ok.",
            f": '{END_MIRI_OUTPUT}'",
        ])
        log_path = self._write_log(log_body)
        result = get_ub_log_eval(self._fake_spec(), log_path)
        self.assertIsNotNone(result)
        self.assertEqual(result["judge"]["judge_type"], "naive")
        self.assertTrue(result["judge"]["unsafe"])
        self.assertFalse(result["judge"]["panic"])


if __name__ == "__main__":
    unittest.main()
