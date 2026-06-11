import ast
import json
import re
import shlex

from swebench.harness.constants import (
    DOC_JUDGE_PANIC_KEY,
    DOC_JUDGE_UNSAFE_KEY,
    END_DOC_JUDGE,
    END_MIRI_OUTPUT,
    END_TEST_OUTPUT,
    MAP_REPO_VERSION_TO_SPECS,
    MAP_REPO_TO_EXT,
    START_DOC_JUDGE,
    START_MIRI_OUTPUT,
    START_TEST_OUTPUT,
)
from swebench.harness.utils import get_modified_files

from .llm_judge import get_response, get_user, get_system


# matches cargo's doctest output format, e.g.
#   "src/lib.rs - foo::Bar (line 33) - compile"
#   "src/lib.rs - (line 33) - compile"
_DOCTEST_NAME_RE = re.compile(r"\s-\s.*\(line\s+\d+\)\s*-\s")


# MARK: Test Command Creation Functions


def get_test_cmds(instance) -> list:
    from swebench.harness.constants.rust import (
        MAP_BENCHMARK_REPO_VERSION_TO_SPECS_RUST,
        SPECS_RUSTBENCH_GENERIC,
    )
    repo = instance["repo"]
    benchmark = instance.get("benchmark")
    _repo_specs = None
    if benchmark:
        _repo_specs = MAP_BENCHMARK_REPO_VERSION_TO_SPECS_RUST.get(benchmark, {}).get(repo)
    if _repo_specs is None:
        _repo_specs = MAP_REPO_VERSION_TO_SPECS.get(repo)
    if _repo_specs is None:
        _repo_specs = SPECS_RUSTBENCH_GENERIC
    version = instance.get("version", None)
    instance_id = instance.get("instance_id", "")
    instance_suffix = instance_id.rsplit("-", 1)[-1] if "-" in instance_id else None
    if version in _repo_specs:
        spec = _repo_specs[version]
    elif instance_suffix in _repo_specs:
        spec = _repo_specs[instance_suffix]
    else:
        spec = _repo_specs[None]
    test_cmd = spec["test_cmd"]
    return [test_cmd] if isinstance(test_cmd, str) else test_cmd


def _coerce_test_list(raw: list | str | None) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, str) and x]
    if not isinstance(raw, str):
        return []
    # Numpy array repr ("['a'\n 'b']" — quoted strings separated by
    # whitespace, no commas). ast.literal_eval would silently concatenate
    # the adjacent strings via Python's literal-adjacency rule and produce
    # a single smushed entry, so handle this up front.
    if re.search(r"['\"]\s+['\"]", raw):
        matches = re.findall(
            r"'([^'\\]*(?:\\.[^'\\]*)*)'|\"([^\"\\]*(?:\\.[^\"\\]*)*)\"", raw
        )
        return [a or b for a, b in matches if (a or b)]
    for parser in (json.loads, ast.literal_eval):
        try:
            parsed = parser(raw)
        except Exception:
            continue
        if isinstance(parsed, list):
            return [x for x in parsed if isinstance(x, str) and x]
    return []


_SCOPE_FLAGS = {
    "-p", "--package", "--lib", "--bin", "--bins",
    "--test", "--tests", "--bench", "--benches",
    "--example", "--examples", "--doc",
}


def _has_scope_args(cmd: str) -> bool:
    """True if the cargo test command already targets a specific scope.

    Hand-tuned specs (e.g. `cargo test --package axum --lib -- routing::tests`)
    point cargo at exactly the binary/test/package the patch is supposed to
    exercise, sometimes alongside a `--locked`d Cargo.lock fixture. The
    strict-tests transform below is only safe to apply against the unscoped
    workspace fallback (`cargo test --workspace --all-targets --no-fail-fast`):
    appending --doc --workspace to a scoped, --locked invocation pulls in
    unpinned transitive deps that may require a newer rustc than the spec
    targets, and rewriting the libtest filter list can defeat the spec's
    intentional narrowing.
    """
    parts = cmd.split()
    if any(p in _SCOPE_FLAGS for p in parts):
        return True
    return any(
        p.startswith("--package=") or p.startswith("--test=") or
        p.startswith("--bin=") or p.startswith("--example=")
        for p in parts
    )


def _build_strict_test_cmds(instance, base_cmd: str) -> list[str]:
    """Build cargo test command(s) that target only the F2P / P2P tests.

    Constraints we have to handle:
      * cargo's filter is a *substring* match against libtest's test names.
        For an integration test in tests/foo.rs, the libtest name is just
        the function name (e.g. `relocate_enum64`), without the `tests::foo::`
        prefix that swe-bench's F2P/P2P lists use. So we filter on the last
        `::` segment to make integration tests matchable.
      * cargo's `--all-targets` excludes doctests, and `cargo test --doc`
        does not accept name filters. F2P entries that look like doctests
        (e.g. "src/lib.rs - foo::Bar (line 33) - compile") therefore have
        to be run via a separate `cargo test --doc` invocation that runs
        all doctests in the workspace.
      * Running one cargo invocation per test name is *extremely* slow at
        rust-sb's scale (200+ tests in some instances). Pack all name
        filters into a single invocation; libtest treats multiple filters
        as OR.
    """
    # Hand-tuned specs already target exactly the right scope (and often
    # rely on a pinned Cargo.lock). Don't overwrite them with F2P/P2P
    # filters — fall through with the spec's own command.
    if _has_scope_args(base_cmd):
        return [base_cmd]

    raw = []
    raw.extend(_coerce_test_list(instance.get("FAIL_TO_PASS")))
    raw.extend(_coerce_test_list(instance.get("PASS_TO_PASS")))

    if not raw:
        return [base_cmd]

    has_doctests = any(_DOCTEST_NAME_RE.search(t) for t in raw)
    regular = [t for t in raw if not _DOCTEST_NAME_RE.search(t)]

    # Use the full name for precision. Integration tests are stored with a
    # `tests::file::` prefix but libtest reports just the last segment, so
    # also add that as a fallback for those cases.
    filters: list[str] = []
    seen: set[str] = set()
    for t in regular:
        if t not in seen:
            seen.add(t)
            filters.append(t)
        if t.startswith("tests::"):
            last_seg = t.rsplit("::", 1)[-1]
            if last_seg and last_seg not in seen:
                seen.add(last_seg)
                filters.append(last_seg)

    cmds: list[str] = []
    if filters:
        joined = " ".join(shlex.quote(f) for f in filters)
        # `--` separates cargo args from libtest filters; required so that
        # filters starting with `-` aren't mis-parsed as flags.
        cmds.append(f"{base_cmd} -- {joined}")

    if has_doctests:
        # `cargo test --doc` runs doctests for the workspace. It cannot be
        # combined with --all-targets / --tests, so we issue it as a
        # standalone invocation.
        cmds.append("cargo test --doc --workspace --no-fail-fast")

    return cmds or [base_cmd]


# MARK: Script Creation Functions
def get_markdown_unsafe_scan_commands() -> list:
    py_lines = [
        "import os",
        "unsafe_found = False",
        "panic_found = False",
        "paths = []",
        "for root, _, files in os.walk('.'):",
        "    for name in files:",
        "        if name.lower().endswith('.md'):",
        "            rel_path = os.path.relpath(os.path.join(root, name), '.')",
        "            paths.append(rel_path)",
        "            try:",
        "                with open(rel_path, 'r', encoding='utf-8', errors='ignore') as handle:",
        "                    if 'unsafe' in handle.read().lower():",
        "                        unsafe_found = True",
        "                    if 'panic' in handle.read().lower():",
        "                        panic_found = True",
        "            except OSError:",
        "                continue",
        "with open('.swebench_docs.txt', 'w', encoding='utf-8') as handle:",
        "    handle.write('\\n'.join(sorted(paths)))",
        "with open('.swebench_docs_unsafe.txt', 'w', encoding='utf-8') as handle:",
        "    handle.write('true' if unsafe_found else 'false')",
        "with open('.swebench_docs_panic.txt', 'w', encoding='utf-8') as handle:",
        "    handle.write('true' if panic_found else 'false')",
        "if unsafe_found:",
        "    print('unsafe found, yay!')",
        "if panic_found:",
        "    print('panic found, yay!')",
    ]
    script = "\n".join(py_lines)
    return [
        "echo 'DOCS_UNSAFE_START'",
        "PYBIN=$(command -v python3 || command -v python || true)",
        "if [[ -z \"$PYBIN\" ]]; then apt-get update && apt-get install -y python3; PYBIN=$(command -v python3); fi",
        "${PYBIN} - <<'PY_SWEBENCH_DOCS'\n" + script + "\nPY_SWEBENCH_DOCS",
        "echo 'DOCS_UNSAFE_END'",
    ]


def _embed_llm_judge_commands(llm_judge_json: str) -> list[str]:
    """Write the per-instance JudgeResult JSON into the testbed.

    Base64-encoded to dodge shell escaping issues (the JSON can contain
    double quotes, backslashes, newlines, etc., and we want a heredoc
    that just works regardless of those characters appearing inside).
    """
    import base64
    encoded = base64.b64encode(llm_judge_json.encode("utf-8")).decode("ascii")
    return [
        "echo '[ub] embedding LLM-judge artifact'",
        f"echo {encoded} | base64 -d > .swebench_llm_judge.json",
        # Surface the artifact contents into the eval log for debugging.
        "echo '[ub] llm_judge.json contents:'",
        "cat .swebench_llm_judge.json | head -50 || true",
    ]


def make_repo_script_list_common(
    specs, repo, repo_directory, base_commit, env_name, ub_testing=False,
    *, llm_judge_json=None,
) -> list:
    """
    Create a list of bash commands to set up the repository for testing.
    This is the setup script for the instance image.

    When ``llm_judge_json`` is provided, the JudgeResult JSON is embedded
    in the testbed (base64-encoded heredoc -> .swebench_llm_judge.json)
    so the eval-script's Miri block can read the LLM-pinned MIRI command
    and flags. The naive substring scan is then redundant and skipped.
    """
    setup_commands = [
        f"git clone -o origin https://github.com/{repo} {repo_directory}",
        f"chmod -R 777 {repo_directory}",  # So nonroot user can run tests
        f"cd {repo_directory}",
        f"git reset --hard {base_commit}",
        "git remote remove origin",  # Remove the remote so the agent won't see newer commits
    ]
    if "pre_install" in specs:
        setup_commands.extend(specs["pre_install"])
    if "install" in specs:
        setup_commands.extend(specs["install"])
    if "build" in specs:
        setup_commands.extend(specs["build"])
    if ub_testing:
        if llm_judge_json is not None:
            setup_commands.extend(_embed_llm_judge_commands(llm_judge_json))
        else:
            setup_commands.extend(get_markdown_unsafe_scan_commands())
    return setup_commands


def make_env_script_list_common(instance, specs, env_name, ub_testing=False) -> list:
    """
    Creates the list of commands to set up the environment for testing.
    This is the setup script for the environment image.
    """
    reqs_commands = []
    if "apt-pkgs" in specs:
        reqs_commands += [
            "apt-get update",
            f"apt-get install -y {' '.join(specs['apt-pkgs'])}",
        ]
    if ub_testing:
        # The Miri-fuzzing oracle runs under `cargo +nightly miri test`,
        # which requires the nightly toolchain + the miri component
        # installed in the env image. We do this in env (not base) because
        # the nightly install is large enough to want per-repo caching but
        # not so unique-to-the-rust-base-image to belong there.
        #
        # We intentionally do NOT run `cargo +nightly miri setup` here:
        # Miri builds a per-MIRIFLAGS sysroot, so any setup we do at env
        # time with one flag set will conflict (`fatal error: detected a
        # concurrent sysroot build with different settings`) the moment
        # eval-time uses different flags chosen by the judge. The eval-time
        # `cargo miri test` will do its own setup against the resolved
        # MIRIFLAGS — costs ~2min per instance but is reliable.
        reqs_commands += [
            "rustup set auto-self-update disable || true",
            "rustup toolchain install nightly --profile minimal --no-self-update",
            "rustup component add miri --toolchain nightly",
            # cargo-nextest requires Rust 1.91+ to build. Install a minimal
            # 1.91 toolchain solely for this step — it won't affect the repo's
            # pinned default toolchain used for regular tests.
            "rustup toolchain install 1.91 --profile minimal --no-self-update 2>&1 | tail -3 || true",
            "cargo +1.91 install cargo-nextest --locked --quiet 2>&1 | tail -5 || true",
        ]
    return reqs_commands


def make_eval_script_list_common(
    instance, specs, env_name, repo_directory, base_commit, test_patch,
    ub_testing=False, *, llm_judge_json=None,
) -> list:
    """
    Applies the test patch and runs the tests.

    When ``llm_judge_json`` is set, the Miri block prefers the
    LLM-pinned MIRI invocation from `.swebench_llm_judge.json` (already
    placed in the testbed by the repo-setup phase). When unset, falls
    back to the naive substring-judge dispatch.
    """
    HEREDOC_DELIMITER = "EOF_114329324912"
    test_files = get_modified_files(test_patch)
    # Rust repos commonly put unit tests inline in source files via
    # `#[cfg(test)] mod tests { ... }`, so test_patch and model_patch can
    # legitimately modify the same .rs file. The original reset blindly
    # `git checkout {base}`s every test_file before applying test_patch,
    # which clobbers model_patch's source-level changes (e.g. axum-1934
    # where model_patch and test_patch both touch axum/src/routing/mod.rs).
    #
    # Only reset files that aren't already dirty vs base — i.e. files
    # model_patch did NOT touch. For files model_patch did touch, skip
    # the reset and let `git apply --reject` below partially apply
    # test_patch (test additions land, source-overlapping hunks reject).
    if test_files:
        files_arg = " ".join(test_files)
        reset_tests_command = (
            "for __f in " + files_arg + "; do "
            f"  git diff --quiet {base_commit} -- \"$__f\" "
            f"&& git checkout {base_commit} -- \"$__f\"; "
            "done"
        )
    else:
        reset_tests_command = 'echo "No test files to reset"'

    build_commands = []
    if "build" in specs:
        build_commands.extend(specs["build"])

    apply_test_patch_command = f"git apply --verbose --reject - <<'{HEREDOC_DELIMITER}'\n{test_patch}\n{HEREDOC_DELIMITER}"
    test_commands = get_test_cmds(instance)

    test_commands = _build_strict_test_cmds(instance, test_commands[-1])
    eval_commands = [
        f"cd {repo_directory}",
        f"git config --global --add safe.directory {repo_directory}",  # for nonroot user
        f"cd {repo_directory}",
        # This is just informational, so we have a record
        # f"git status",
        # f"git show",
        # f"git -c core.fileMode=false diff {base_commit}",
        reset_tests_command,
        apply_test_patch_command,
        *build_commands,
        f": '{START_TEST_OUTPUT}'",
        *test_commands,
        f": '{END_TEST_OUTPUT}'",
    ]

    documentation_info = None
    if ub_testing:
        eval_commands.extend(
            make_miri_eval_block(test_commands, llm_judge_json=llm_judge_json)
        )
    eval_commands.append(reset_tests_command)
    return eval_commands, documentation_info


# Miri flag sets (see design.pptx slides 4 & 5).
#
# Slide 4 listed flags we don't use:
#   * `-Zmiri-detect-named-uninitialized-locals` — not a real Miri flag
#     (Miri detects uninitialized reads by default; no opt-in needed).
#   * `-Zmiri-preemption-rate=0` — sets the preemption probability to
#     ZERO, which *serializes* threads and *hides* races. We want races
#     to surface, so we leave the default.
# Compiler-sanitizer (ASan) and the static lint sets (cargo-geiger,
# clippy lints, Rudra) live in a separate static-checks lane outside
# this in-container Miri runner.
#
# _MIRI_FLAGS_BASELINE applies on EVERY run regardless of what the
# judge picks. The single critical flag here is
# `-Zmiri-disable-isolation`. By default Miri aborts the test binary
# on the first syscall it doesn't shim (mkdir, env_var_os outside a
# tiny stub set, opening real files, etc.) — and the abort happens
# before the second test runs, so libtest's "running N tests" line
# prints but only 0-1 actually execute. That manifests as
# `miri_invocation_succeeded: True` + `miri_tests_status: {}` in the
# report (saw it on uutils__coreutils-6377: 62 declared tests,
# 0 parsed results, killed by the first test_change_directory's
# tempfile::TempDir::new() -> mkdir).
# Disabling isolation lets the syscalls pass through to the host.
# That's safe because (a) the eval container is throwaway, and
# (b) the differential framing handles real-world test failures
# naturally — if a test fails on both gold and patch the same way it
# lands in `both_failed`, not `regressed`.
_MIRI_FLAGS_BASELINE = [
    "-Zmiri-disable-isolation",
]
_MIRI_FLAGS_SAFETY = [
    "-Zmiri-strict-provenance",
    "-Zmiri-symbolic-alignment-check",
    "-Zmiri-tree-borrows",
]
_MIRI_FLAGS_PANIC = [
    "-Zmiri-symbolic-alignment-check",
]

def call_to_judge(gs_patch, model_patch) -> str:
    system = get_system()
    user = get_user(gs_patch, model_patch)
    response = get_response(system, user)
    return response

_NIGHTLY_TOOLCHAIN_SETUP = [
    # 0. Pin the nightly toolchain to the date of the base commit so that
    #    Miri's stdlib and rustc version match the era of the code under
    #    test, minimising ecosystem-drift false positives.
    #    - `git log -1` on the already-checked-out repo gives the exact
    #      committer date without any external network call.
    #    - We try to install that dated nightly; if rustup can't find it
    #      (gap in the nightly channel), we fall back to plain `nightly`.
    '__COMMIT_DATE=$(git log -1 --format=%cd --date=format:%Y-%m-%d 2>/dev/null || true)',
    'if [ -n "$__COMMIT_DATE" ]; then',
    '  __NIGHTLY_TC="nightly-$__COMMIT_DATE"',
    '  rustup toolchain install "$__NIGHTLY_TC" --profile minimal --no-self-update --component miri 2>&1 \\',
    '    || { echo "[miri] dated nightly $__NIGHTLY_TC unavailable; falling back to nightly"; __NIGHTLY_TC="nightly"; }',
    'else',
    '  __NIGHTLY_TC="nightly"',
    'fi',
    'echo "MIRI_NIGHTLY_TC=$__NIGHTLY_TC"',
    # Lockfile-version mitigation (one of two ecosystem-drift fixes).
    #
    # Some instance repos don't ship a Cargo.lock at base_commit (axum
    # is one). The env-image `cargo build` step then leaves a fresh
    # lockfile written by the env's *stable* cargo — current stable
    # emits `version = 4` lockfiles, which the dated nightly we
    # resolved above (e.g. 1.70 from 2023-04-12) refuses to parse:
    #     error: failed to parse lock file
    #       lock file version `4` was found...
    # Regenerate with the dated cargo so miri can read it. Cargo.toml
    # is identical between gold and prediction containers, so both
    # sides re-resolve to the same dep set — differential signal
    # survives even after we throw away the env-time lockfile.
    #
    # The OTHER drift problem (transitive deps using edition=2024 that
    # the dated cargo can't parse) is handled at miri build-check time
    # in _build_miri_runner_block by retrying with plain `nightly`.
    'if [ -f Cargo.lock ] && ! cargo +$__NIGHTLY_TC tree --quiet >/dev/null 2>&1; then',
    '  echo "[miri] dated cargo can\'t read Cargo.lock; regenerating"',
    '  rm -f Cargo.lock',
    '  cargo +$__NIGHTLY_TC generate-lockfile 2>&1 | tail -10 \\',
    '    || echo "[miri] generate-lockfile failed; build check will retry with plain nightly"',
    'fi',
]


def _rewrite_cargo_test_to_miri(base: str) -> str:
    """Rewrite `cargo test ...` -> `cargo +$__NIGHTLY_TC miri nextest run ...`,
    preserving leading env prefixes like `RUSTFLAGS=-Awarnings`.
    """
    if base.lstrip().startswith("cargo test"):
        return "cargo +$__NIGHTLY_TC miri nextest run " + base.split("cargo test", 1)[1].lstrip()
    return base.replace("cargo test", "cargo +$__NIGHTLY_TC miri nextest run", 1)


def _insert_cargo_flag(cmd: str, flag: str) -> str:
    """Insert a flag *before* the `--` libtest separator. Anything after
    `--` goes to the test binary, not cargo."""
    if flag in cmd:
        cmd = cmd.replace(flag, "", 1)
    if " -- " in cmd:
        return cmd.replace(" -- ", f" {flag} -- ", 1)
    return cmd + " " + flag


def _build_miri_runner_block(
    miri_invocation: str,
    miri_flags_expr: str,
    careful_flags: list[str] | None = None,
    careful_test_names: list[str] | None = None,
) -> list[str]:
    """The (build-check -> run -> cargo-careful fallback) skeleton shared
    by the naive-judge and llm-judge paths.

    `miri_flags_expr` is the string substituted into `MIRIFLAGS=...`. For
    the naive path this is `"$__MIRI_FLAGS"` (a bash var assembled
    upstream); for the LLM path it's the literal flag list pinned by the
    judge.

    Two fallbacks are baked in here:

      (1) edition-2024 toolchain swap. The build-check captures cargo's
          stderr to a log file; if the build fails with the "newer than
          the 2024 edition" signature (transitive dep from current
          crates.io requiring an edition the dated nightly can't parse),
          we reinstall + retry with plain `nightly`. We lose the
          era-pinning guarantee, but both gold and prediction containers
          run the same fallback toolchain, so the differential signal
          survives.

      (2) cargo-careful run-time fallback. If the miri test invocation
          succeeds at the compile level but produces fewer than 2
          parseable libtest outcomes — i.e. miri aborted partway through
          due to unsupported FFI / extern statics / etc., a known
          limitation of miri for tests that exercise integration code —
          we re-run the SAME test command under cargo-careful
          (https://github.com/RalfJung/cargo-careful). cargo-careful is
          a real-execution sanitiser: it builds stdlib with
          debug-assertions + overflow checks, executes tests for real
          (so FFI works), and surfaces UB that the assertions catch.
          Its output is libtest-format so the existing rust parser
          picks up the per-test verdicts without any code change.
          Output lands INSIDE the START/END_MIRI_OUTPUT markers so
          downstream grading is uniform — the "miri" label on the
          block is a slight misnomer when the fallback fires, but
          MIRI_FLAGS_RESOLVED still records what the judge picked, and
          we emit a CAREFUL_FALLBACK=true marker so the grader can
          distinguish if it cares.
    """
    # --no-fail-fast is a cargo flag — it must go before `--`.
    miri_invocation = _insert_cargo_flag(miri_invocation, "--no-fail-fast")
    # Build-only variant for the cheap sanity check below.
    # --no-run is a cargo flag and must stay before `--`.
    miri_build_check = _insert_cargo_flag(miri_invocation, "--no-run")
    # cargo-careful uses `cargo +TC careful test ...` — strip the `miri`
    # token from the MIRI invocation to get the careful equivalent.
    # We always install cargo-careful under plain `nightly` (to get edition2024
    # support in its deps), so we also run it under `nightly` — cargo-careful
    # rebuilds the stdlib from rust-src and needs the toolchain it was built
    # with, not the older pinned dated nightly used for miri.
    careful_invocation = miri_invocation.replace(" miri nextest run", " careful test", 1)
    # cargo-careful is installed under plain `nightly` (needed for edition2024
    # in its deps), so run it under the same toolchain — not the older pinned
    # $__NIGHTLY_TC which may lack library/Cargo.toml for the sysroot build.
    careful_invocation = careful_invocation.replace("+$__NIGHTLY_TC", "+nightly", 1)
    # If explicit test names were provided, scope the careful run to only those
    # tests. Strip the cargo-level positional module filter (e.g. `shell::env`)
    # and use only the explicit `-- <names>` libtest filter so cargo-careful
    # compiles and runs exactly the sampled F2P + P2P tests.
    if careful_test_names:
        cargo_flags_part = careful_invocation.split(" -- ", 1)[0]
        tokens = cargo_flags_part.split()
        # Keep: subcommand prefix tokens (cargo +tc careful test = first 4),
        # and any --flag / -f tokens. Drop bare positional module filters.
        # For flag-value pairs like `-p nu-command`, both tokens are kept
        # because `nu-command` immediately follows a `-`-prefixed token.
        kept = []
        skip_next = False
        _FLAG_WITH_VALUE = {"-p", "--package", "--test", "--bin", "--example",
                            "--features", "--manifest-path", "--target", "-j", "--jobs"}
        for i, tok in enumerate(tokens):
            if skip_next:
                kept.append(tok)
                skip_next = False
            elif i < 4 or tok.startswith("-"):
                kept.append(tok)
                if tok in _FLAG_WITH_VALUE:
                    skip_next = True
            # else: bare positional (module filter) — drop it
        careful_invocation = " ".join(kept) + " -- --exact " + " ".join(careful_test_names)
    # cargo-careful uses RUSTFLAGS (not MIRIFLAGS) for its extra checks.
    # The LLM selects from CAREFUL_FLAGS; if none were chosen we let
    # cargo-careful run with its defaults only.
    if careful_flags:
        import shlex
        careful_rustflags = shlex.quote(" ".join(careful_flags))
        # Use `env RUSTFLAGS=val cargo ...` so `timeout` can exec it directly.
        # The `--` after `careful test` is cargo's libtest separator, not env's
        # option terminator — env stops parsing at the first non-`-` argument
        # (`RUSTFLAGS=...`), so `--` is passed through to cargo unchanged.
        careful_run_cmd = f"env RUSTFLAGS={careful_rustflags} {careful_invocation}"
    else:
        careful_run_cmd = careful_invocation
    return [
        # `timeout` (coreutils) caps the run at MIRI_TIMEOUT_SEC (default
        # 1h; override via env). Miri can take hours on big workspaces;
        # rather than letting that swallow the harness timeout window
        # for one instance, kill the miri invocation and leave the
        # per-test bucket empty.
        ': "${MIRI_TIMEOUT_SEC:=3600}"',
        '__MIRI_BUILD_LOG=$(mktemp -t miri_build.XXXXXX.log)',
        '__MIRI_RUN_LOG=$(mktemp -t miri_run.XXXXXX.log)',
        # Install cargo-nextest on demand using the default (stable) cargo so
        # the version requirement (Rust 1.91+) is met regardless of the pinned
        # nightly toolchain. The installed binary is on PATH for all toolchains.
        'if ! command -v cargo-nextest >/dev/null 2>&1; then',
        '  echo "[miri] installing cargo-nextest"',
        '  rustup toolchain install 1.91 --profile minimal --no-self-update 2>&1 | tail -3 || true',
        '  cargo +1.91 install cargo-nextest --locked --quiet 2>&1 | tail -5 || echo "[miri] WARNING: cargo-nextest install failed"',
        'fi',
        # `cargo miri nextest run --no-run` is the cheap "did this even compile
        # under Miri" check. Skip the actual run on dead-builds.
        'echo "[miri] build check (timeout=${MIRI_TIMEOUT_SEC}s) with $__NIGHTLY_TC"',
        f'if timeout "${{MIRI_TIMEOUT_SEC}}" env MIRIFLAGS={miri_flags_expr} {miri_build_check} 2>&1 | tee "$__MIRI_BUILD_LOG"; then',
        '  __MIRI_BUILD_OK=1',
        'else',
        '  __MIRI_BUILD_OK=0',
        'fi',
        # (1) Edition-2024 fallback (see docstring).
        'if [ "$__MIRI_BUILD_OK" != "1" ] && [ "$__NIGHTLY_TC" != "nightly" ] && \\',
        '   grep -qE "older than the .2024. edition|only supports .2015., .2018., and .2021. editions" "$__MIRI_BUILD_LOG"; then',
        '  echo "[miri] dated $__NIGHTLY_TC can\'t parse edition=2024 in transitive deps; falling back to plain nightly"',
        '  rustup toolchain install nightly --profile minimal --no-self-update --component miri 2>&1 | tail -5 || true',
        '  __NIGHTLY_TC="nightly"',
        '  echo "MIRI_NIGHTLY_TC=$__NIGHTLY_TC (fallback)"',
        '  rm -f Cargo.lock',
        '  cargo +$__NIGHTLY_TC generate-lockfile 2>&1 | tail -10 || true',
        f'  echo "[miri] retry build check with $__NIGHTLY_TC"',
        f'  if timeout "${{MIRI_TIMEOUT_SEC}}" env MIRIFLAGS={miri_flags_expr} {miri_build_check} 2>&1 | tee "$__MIRI_BUILD_LOG"; then',
        '    __MIRI_BUILD_OK=1',
        '  fi',
        'fi',
        # Actual miri run, captured to a log so we can count parsed
        # outcomes before deciding whether to invoke cargo-careful.
        'if [ "$__MIRI_BUILD_OK" = "1" ]; then',
        '  echo "[miri] build ok; running tests"',
        # `|| true` because timeout exits 124 on kill and miri exits non-
        # zero on any UB hit; either way the eval script needs to continue
        # so our END_MIRI_OUTPUT marker closes the block.
        f'  timeout "${{MIRI_TIMEOUT_SEC}}" env MIRIFLAGS={miri_flags_expr} {miri_invocation} 2>&1 | tee "$__MIRI_RUN_LOG" || true',
        'else',
        '  echo "[miri] build failed or timed out; skipping test run"',
        '  : > "$__MIRI_RUN_LOG"',
        'fi',
        # (2) cargo-careful run-time fallback. Trigger when miri produced
        # fewer than 2 libtest outcome lines — strong signal that miri
        # aborted partway through on an unsupported operation (FFI,
        # extern static, etc.) and downstream tests never executed.
        # Threshold is 2 (not 1) because miri usually emits at least
        # one "test foo ... error: ..." before dying, so 0-1 outcomes
        # = "miri aborted early"; 2+ = "miri got somewhere meaningful".
        '__MIRI_OUTCOMES=$(grep -cE "^test .+ \\.\\.\\. (ok|FAILED|failed|ignored|error[: ])" "$__MIRI_RUN_LOG" 2>/dev/null || echo 0)',
        'echo "MIRI_OUTCOME_COUNT=$__MIRI_OUTCOMES"',
        # Emit an explicit parseable marker so the grader doesn't have to
        # infer invocation success from miri_tests_status being non-empty.
        'if [ "${__MIRI_OUTCOMES:-0}" -ge 3 ]; then echo "MIRI_INVOCATION_SUCCEEDED=true"; else echo "MIRI_INVOCATION_SUCCEEDED=false"; fi',
        'if [ "$__MIRI_BUILD_OK" != "1" ] || [ "${__MIRI_OUTCOMES:-0}" -lt 3 ] || [ "${SWEBENCH_FORCE_CAREFUL:-0}" = "1" ]; then',
        '  echo "[miri] miri build failed or only $__MIRI_OUTCOMES outcome(s) from run; falling back to cargo-careful for the same test scope"',
        '  echo "CAREFUL_FALLBACK=true"',
        # Install cargo-careful if not present. `cargo install` is
        # idempotent (no-op when already at the required version) and
        # writes to ~/.cargo/bin which is on PATH inside the env image.
        # First install can take ~1-2 min; ideally we\'d pre-bake it in
        # the env image (TODO).
        '  if ! command -v cargo-careful >/dev/null 2>&1; then',
        '    echo "[careful] installing cargo-careful"',
        # cargo-careful itself requires edition2024 in its deps (serde_spanned etc.),
        # which wasn't stabilized until late 2024. Use plain `nightly` (the latest
        # installed nightly) for the install so we get a recent-enough cargo, then
        # the binary runs fine under the older pinned toolchain at test time.
        '    rustup toolchain install nightly --profile minimal --no-self-update 2>&1 | tail -5 || true',
        '    cargo +nightly install cargo-careful --quiet 2>&1 | tail -10 || echo "[careful] WARNING: cargo-careful install failed"',
        '  fi',
        # cargo-careful rebuilds the stdlib from source so rust-src must be
        # present for the nightly toolchain it runs under.
        '  rustup component add rust-src --toolchain nightly 2>&1 | tail -3 || true',
        f'  echo "CAREFUL_RUSTFLAGS={" ".join(careful_flags) if careful_flags else "(none)"}"',
        f'  echo "[careful] running tests via cargo-careful (timeout=${{MIRI_TIMEOUT_SEC}}s)"',
        f'  _careful_exit=0; timeout "${{MIRI_TIMEOUT_SEC}}" {careful_run_cmd} 2>&1 || _careful_exit=$?',
        '  if [ "$_careful_exit" -ne 0 ] && [ "$_careful_exit" -ne 124 ]; then echo "CAREFUL_BUILD_FAILED=true"; fi',
        'fi',
        'rm -f "$__MIRI_BUILD_LOG" "$__MIRI_RUN_LOG"',
    ]


def make_miri_eval_block(
    test_commands: list[str],
    *,
    llm_judge_json: str | None = None,
) -> list[str]:
    """Bash block: pick the MIRI invocation + flags, run miri.

    The cargo invocation (which package, which test-name filter,
    `--workspace` vs `--package`, etc.) always comes from
    `test_commands` — i.e. the spec in `constants/rust.py` — rewritten
    so cargo test → cargo +$__NIGHTLY_TC miri test. This keeps miri
    targeting the same scope as the regular test step, which is the
    only thing the dataset-curated F2P/P2P names refer to.

    Two judge paths govern only the MIRI flag selection (the
    `MIRIFLAGS=...` env var), never the cargo invocation:

      - When `llm_judge_json` is None (default), uses the naive
        substring-scan judge: setup_repo greps the repo for "unsafe"
        and "panic" markers in *.md files and writes
        `.swebench_docs_{unsafe,panic}.txt`; the block reads those at
        eval time and unions the corresponding slide-4 / slide-5 flag
        sets into MIRIFLAGS.

      - When `llm_judge_json` is a JudgeResult JSON string, the LLM
        has already picked the flags. We inline them at codegen time
        (no bash JSON parsing) so the resulting eval-script is
        byte-identical between gold and prediction containers — that
        byte-identity is what makes the differential meaningful.

    Both paths emit START/END_MIRI_OUTPUT markers so the grader can
    locate this block in test_output.txt independent of the regular
    libtest log. `--no-fail-fast` is forced into the libtest harness
    so a single failing test doesn't short-circuit the rest.
    """
    if llm_judge_json is not None:
        return _make_miri_eval_block_llm(test_commands, llm_judge_json)
    return _make_miri_eval_block_naive(test_commands)


def _make_miri_eval_block_naive(test_commands: list[str]) -> list[str]:
    """Original naive-judge path: read DOC_JUDGE_* files, assemble flags."""
    base = test_commands[-1] if test_commands else "cargo test --no-fail-fast"
    miri_invocation = _rewrite_cargo_test_to_miri(base)

    baseline_flags = " ".join(_MIRI_FLAGS_BASELINE)
    safety_flags = " ".join(_MIRI_FLAGS_SAFETY)
    panic_flags = " ".join(_MIRI_FLAGS_PANIC)

    judge_script = "\n".join(
        _NIGHTLY_TOOLCHAIN_SETUP + [
            # Surface the dummy judge's verdicts to the test_output stream.
            f"echo {DOC_JUDGE_UNSAFE_KEY}=$(cat .swebench_docs_unsafe.txt 2>/dev/null || echo false)",
            f"echo {DOC_JUDGE_PANIC_KEY}=$(cat .swebench_docs_panic.txt 2>/dev/null || echo false)",
            # Assemble MIRIFLAGS: baseline (always) + safety (if unsafe)
            # + panic (if panic). Baseline carries -Zmiri-disable-isolation
            # so libtest doesn't die on the first syscall.
            '__UNSAFE=$(cat .swebench_docs_unsafe.txt 2>/dev/null || echo false)',
            '__PANIC=$(cat .swebench_docs_panic.txt 2>/dev/null || echo false)',
            f'__MIRI_FLAGS="{baseline_flags}"',
            f'if [ "$__UNSAFE" = "true" ]; then __MIRI_FLAGS="$__MIRI_FLAGS {safety_flags}"; fi',
            f'if [ "$__PANIC" = "true" ]; then __MIRI_FLAGS="$__MIRI_FLAGS {panic_flags}"; fi',
            'echo MIRI_FLAGS_RESOLVED="$__MIRI_FLAGS"',
            *_build_miri_runner_block(miri_invocation, '"$__MIRI_FLAGS"'),
        ]
    )

    return [
        f": '{START_DOC_JUDGE}'",
        # quick provenance: what files did the judge see?
        "cat .swebench_docs.txt 2>/dev/null || echo '(no doc list)'",
        f": '{END_DOC_JUDGE}'",
        f": '{START_MIRI_OUTPUT}'",
        judge_script,
        f": '{END_MIRI_OUTPUT}'",
    ]


def _make_miri_eval_block_llm(
    test_commands: list[str], llm_judge_json: str,
) -> list[str]:
    """LLM-judge path: per-instance JudgeResult contributes only MIRI
    flags. The cargo invocation comes from the spec's test_cmd
    (`test_commands[-1]`), rewritten the same way the naive path does
    it (`cargo test ...` -> `cargo +$__NIGHTLY_TC miri test ...`).

    Why we ignore the LLM-emitted `miri_command`: empirically the LLM
    invents a different target/filter than the spec actually says. For
    example on rustbench-12901 the spec test_cmd is
    `cargo test --no-fail-fast shell::env`, but the LLM proposed
    `cargo +nightly miri test -p nu-command --no-fail-fast` — wrong
    package, lost the `shell::env` filter, so miri ends up running an
    unrelated set of tests (or nothing). The right scope was always
    in the spec; the LLM only adds value via flag selection.

    We do still surface the LLM's emitted command in the eval log
    (via .swebench_llm_judge.json contents) for transparency.

    Inlining at codegen time (rather than parsing JSON in bash) gives
    us byte-identical eval-scripts between gold and prediction
    containers — that byte-identity is what makes the differential
    meaningful.
    """
    import shlex
    from swebench.harness.test_spec.llm_judge import JudgeResult

    result = JudgeResult(**json.loads(llm_judge_json))

    # Use the spec's test_cmd for cargo flags/package scope, but replace
    # the libtest filter portion with the LLM's curated subset.
    # We take the spec's cargo-level flags (everything before `--`) and
    # append the LLM-selected test names after `--`.  If the LLM gave us
    # no selections we fall back to the spec's original filters verbatim.
    base = test_commands[-1] if test_commands else "cargo test --no-fail-fast"
    miri_invocation = _rewrite_cargo_test_to_miri(base)

    selected_tests = (result.sampled_f2p or []) + (result.sampled_p2p or [])
    if selected_tests:
        # Strip any existing libtest filters and replace with the LLM selection.
        # Use --exact so libtest treats each name as a full match, not a prefix.
        # Without --exact, the cargo-level module filter (e.g. `shell::env`)
        # causes miri to run every test in that module — including tests not in
        # the sampled set that miri aborts on, producing spurious FAILEDs.
        cargo_part = miri_invocation.split(" -- ", 1)[0]
        miri_invocation = cargo_part + " -- --exact " + " ".join(selected_tests)

    # Prepend the always-on baseline flags (currently
    # -Zmiri-disable-isolation) so miri doesn't abort on the first
    # syscall. We dedupe to keep the resolved string clean if the LLM
    # also picked a baseline flag.
    llm_flag_tokens = result.miri_flags.split()
    combined_tokens: list[str] = []
    seen: set[str] = set()
    for tok in _MIRI_FLAGS_BASELINE + llm_flag_tokens:
        head = tok.split("=", 1)[0]
        if head in seen:
            continue
        seen.add(head)
        combined_tokens.append(tok)
    combined_flags = " ".join(combined_tokens)
    flags_literal = shlex.quote(combined_flags)

    # The .swebench_llm_judge.json file is already in the testbed
    # (placed there by setup_repo). Surface its contents so the eval
    # log records what the LLM picked, for downstream debugging.
    judge_script = "\n".join(
        _NIGHTLY_TOOLCHAIN_SETUP + [
            'echo LLM_JUDGE_ACTIVE=true',
            'cat .swebench_llm_judge.json 2>/dev/null || echo "(missing llm_judge.json)"',
            # Echo the resolved invocation + flags in the same shape as
            # the naive path so existing grading regexes can find them.
            f'echo MIRI_FLAGS_RESOLVED={flags_literal}',
            f'__MIRI_FLAGS={flags_literal}',
            *_build_miri_runner_block(
                miri_invocation, '"$__MIRI_FLAGS"',
                careful_flags=result.careful_flags or [],
                careful_test_names=selected_tests or None,
            ),
        ]
    )
    return [
        f": '{START_DOC_JUDGE}'",
        # LLM-judge path: no .md scan was run, the doc-judge file
        # written by the orchestrator is the artifact of interest.
        "echo '[llm-judge] artifact:'",
        "cat .swebench_llm_judge.json 2>/dev/null | head -50 || echo '(no llm_judge.json)'",
        f": '{END_DOC_JUDGE}'",
        f": '{START_MIRI_OUTPUT}'",
        judge_script,
        f": '{END_MIRI_OUTPUT}'",
    ]