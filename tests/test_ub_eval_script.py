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

    def test_no_fail_fast_before_double_dash(self):
        cmd = make_miri_eval_block(
            ["cargo test --package axum --lib -- routing::tests::fallback"]
        )
        for line in _flatten(cmd):
            if "--no-fail-fast" in line and "miri test" in line and "--no-run" not in line:
                idx_nff = line.index("--no-fail-fast")
                idx_dd = line.index(" -- ")
                self.assertLess(idx_nff, idx_dd, f"--no-fail-fast must precede `--`, got: {line!r}")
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
        """Slide 4/5 listed three flags that don't do what they claim.
        They MUST NOT appear in the script."""
        cmd = make_miri_eval_block(["cargo test"])
        joined = "\n".join(cmd)
        # value-less flag — not a real assignment
        self.assertNotIn("-Zmiri-disable-isolation=false", joined)
        # not a real flag at all
        self.assertNotIn("-Zmiri-detect-named-uninitialized-locals", joined)
        # this *hides* races (serializes threads), opposite of intent
        self.assertNotIn("-Zmiri-preemption-rate=0", joined)

    # --- timeout + build-check short-circuit ----------------------------

    def test_timeout_wrapping(self):
        cmd = make_miri_eval_block(["cargo test"])
        joined = "\n".join(cmd)
        self.assertIn('MIRI_TIMEOUT_SEC', joined)
        self.assertIn('timeout "${MIRI_TIMEOUT_SEC}"', joined)

    def test_build_check_then_run(self):
        cmd = make_miri_eval_block(["cargo test --workspace"])
        flat = _flatten(cmd)
        # Build-check line uses --no-run; run line does not.
        no_run_lines = [l for l in flat if "--no-run" in l and "miri test" in l]
        run_lines = [l for l in flat if "miri test" in l and "--no-run" not in l and "timeout" in l]
        self.assertEqual(len(no_run_lines), 1, f"expected exactly 1 build-check line, got {no_run_lines}")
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


if __name__ == "__main__":
    unittest.main()
