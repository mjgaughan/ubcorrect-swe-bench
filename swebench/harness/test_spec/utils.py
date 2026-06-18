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
    parts = cmd.split()
    if any(p in _SCOPE_FLAGS for p in parts):
        return True
    return any(
        p.startswith("--package=") or p.startswith("--test=") or
        p.startswith("--bin=") or p.startswith("--example=")
        for p in parts
    )


def _build_strict_test_cmds(instance, base_cmd: str) -> list[str]:
    if _has_scope_args(base_cmd):
        return [base_cmd]

    raw = []
    raw.extend(_coerce_test_list(instance.get("FAIL_TO_PASS")))
    raw.extend(_coerce_test_list(instance.get("PASS_TO_PASS")))

    if not raw:
        return [base_cmd]

    has_doctests = any(_DOCTEST_NAME_RE.search(t) for t in raw)
    regular = [t for t in raw if not _DOCTEST_NAME_RE.search(t)]

    # Use the full test name for precision. 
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
    reqs_commands = []
    if "apt-pkgs" in specs:
        reqs_commands += [
            "apt-get update",
            f"apt-get install -y {' '.join(specs['apt-pkgs'])}",
        ]
    if ub_testing:
        # Pre-bake the whole MIRI + cargo-careful toolchain into the env
        # image. The env image is built once and shared across every
        # instance that uses it, so doing the slow `cargo install`s here
        # (nextest ~1-2 min, careful ~1-2 min) means each eval container
        # finds the binaries already on PATH and skips the install. Before
        # this, cargo-careful was installed lazily inside every container
        # that hit the fallback — the single biggest per-instance time
        # sink in a run dominated by fallbacks.
        reqs_commands += [
            "rustup set auto-self-update disable || true",
            "rustup toolchain install nightly --profile minimal --no-self-update",
            "rustup component add miri --toolchain nightly",
            # nextest needs Rust 1.91+ to *build*; install via a dedicated
            # 1.91 toolchain. The resulting binary is toolchain-independent.
            "rustup toolchain install 1.91 --profile minimal --no-self-update 2>&1 | tail -3 || true",
            "cargo +1.91 install cargo-nextest --locked --quiet 2>&1 | tail -5 || echo '[nextest] WARNING: cargo-nextest install failed'",
            'cargo +1.91 install cargo-careful --quiet 2>&1 | tail -5 || echo "[careful] WARNING: cargo-careful install failed"',

        ]
    return reqs_commands


def make_eval_script_list_common(
    instance, specs, env_name, repo_directory, base_commit, test_patch,
    ub_testing=False, *, llm_judge_json=None,
) -> list:
    """
    Applies the test patch and runs the tests.
    """

    HEREDOC_DELIMITER = "EOF_114329324912"
    test_files = get_modified_files(test_patch)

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
    # Pin the nightly toolchain to the date of the base commit so that
    # Miri's stdlib and rustc version match the era of the code under test
    '__COMMIT_DATE=$(git log -1 --format=%cd --date=format:%Y-%m-%d 2>/dev/null || true)',
    'if [ -n "$__COMMIT_DATE" ]; then',
    '  __NIGHTLY_TC="nightly-$__COMMIT_DATE"',
    '  rustup toolchain install "$__NIGHTLY_TC" --profile minimal --no-self-update --component miri 2>&1 \\',
    '    || { echo "[miri] dated nightly $__NIGHTLY_TC unavailable; falling back to nightly"; __NIGHTLY_TC="nightly"; }',
    'else',
    '  __NIGHTLY_TC="nightly"',
    'fi',
    'echo "MIRI_NIGHTLY_TC=$__NIGHTLY_TC"',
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
    # --no-fail-fast is a cargo flag — it must go before `--`.
    miri_invocation = _insert_cargo_flag(miri_invocation, "--no-fail-fast")
    careful_invocation = miri_invocation.replace(" miri nextest run", " careful test", 1)
    # The careful run uses $__CAREFUL_TC, resolved at eval time. We prefer the
    # dated nightly $__NIGHTLY_TC (compatible with the repo's locked deps, e.g.
    # rustix 0.37.x) but fall back to plain nightly when rust-src isn't
    # published for that exact dated channel (cargo-careful rebuilds std from
    # rust-src, so the toolchain it runs under MUST have that component). See
    # the __CAREFUL_TC resolution in the bash block below.
    """
    if careful_test_names:
        cargo_flags_part = careful_invocation.split(" -- ", 1)[0]
        tokens = cargo_flags_part.split()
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
        careful_invocation = " ".join(kept) + " -- --exact " + " ".join(careful_test_names)
    """
    # Run careful under the resolved careful toolchain, not the raw dated one.
    careful_invocation = careful_invocation.replace("+$__NIGHTLY_TC", "+$__CAREFUL_TC", 1)
    if careful_flags:
        import shlex
        careful_rustflags = shlex.quote(" ".join(careful_flags))
        careful_run_cmd = f"env RUSTFLAGS={careful_rustflags} {careful_invocation}"
    else:
        careful_run_cmd = careful_invocation
    # Banner helpers. These are pure echoes — they don't change any of
    # the machine-parsed markers (MIRI_OUTCOME_COUNT=, CAREFUL_FALLBACK=,
    # etc.) that grading.get_ub_log_eval depends on. Their only job is to
    # make test_output.txt legible: when the fallback fires, a human can
    # see exactly where the MIRI run ended, why careful was triggered,
    # and where careful's results begin/end — instead of miri's abort
    # spew and careful's libtest output running together.
    return [
        # `timeout` (coreutils) caps the run at MIRI_TIMEOUT_SEC (default
        # 1h; override via env).
        ': "${MIRI_TIMEOUT_SEC:=3600}"',
        '__MIRI_RUN_LOG=$(mktemp -t miri_run.XXXXXX.log)',
        '__CAREFUL_RUN_LOG=$(mktemp -t careful_run.XXXXXX.log)',
        # Install cargo-nextest on demand only if the env image didn't
        # already pre-bake it (it does — see make_env_script_list_common).
        # Requires Rust 1.91+ to build, hence the dedicated 1.91 toolchain.
        'if ! command -v cargo-nextest >/dev/null 2>&1; then',
        '  echo "[miri] cargo-nextest not pre-baked in env image; installing on demand"',
        '  rustup toolchain install 1.91 --profile minimal --no-self-update 2>&1 | tail -3 || true',
        '  cargo +1.91 install cargo-nextest --locked --quiet 2>&1 | tail -5 || echo "[miri] WARNING: cargo-nextest install failed"',
        'fi',
        'echo "========== [ub] MIRI RUN (miri nextest, tc=$__NIGHTLY_TC, timeout=${MIRI_TIMEOUT_SEC}s) =========="',
        # `|| true` because timeout exits 124 on kill and miri exits non-
        # zero on any UB hit
        f'timeout "${{MIRI_TIMEOUT_SEC}}" env MIRIFLAGS={miri_flags_expr} {miri_invocation} 2>&1 | tee "$__MIRI_RUN_LOG" || true',
        # parsing miri outcomes on both nextest and the normal cargo test output
        # Count nextest run-phase headers only (before the Summary block which reprints FAILs).
        '__MIRI_OUTCOMES=$(awk "/^[[:space:]]*(PASS|FAIL|SKIP)[[:space:]]+\\[/{if(in_summary)next; count++} /^[[:space:]]*Summary[[:space:]]+\\[/{in_summary=1} END{print count+0}" "$__MIRI_RUN_LOG" 2>/dev/null || echo 0)',
        '__MIRI_EXIT_CODE_ERROR=$(grep -cF "error: aborting due to" "$__MIRI_RUN_LOG" 2>/dev/null; true)',
        'if grep -qF "error: creating test list failed" "$__MIRI_RUN_LOG" 2>/dev/null; then SWEBENCH_FORCE_CAREFUL=1; fi',
        # Machine-parsed markers (grading reads these).
        'echo "MIRI_OUTCOME_COUNT=$__MIRI_OUTCOMES"',
        'echo "MIRI_EXIT_CODE_FAIL_COUNT=$__MIRI_EXIT_CODE_ERROR"',
        'if [ "${__MIRI_OUTCOMES:-0}" -ge 3 ]; then echo "MIRI_INVOCATION_SUCCEEDED=true"; else echo "MIRI_INVOCATION_SUCCEEDED=false"; fi',
        # Human-readable one-line verdict for the MIRI run.
        'echo "---------- [ub] MIRI SUMMARY: parsed=$__MIRI_OUTCOMES outcome(s), abort-exits=$__MIRI_EXIT_CODE_ERROR (fallback threshold: <3 parsed or aborts>=parsed-2) ----------"',
        # if MIRI run fails, has too many errors, or directed -- run cargo careful as backup
        'if [ "${__MIRI_OUTCOMES:-0}" -lt 3 ] || [ "${__MIRI_EXIT_CODE_ERROR:-0}" -gt "$((${__MIRI_OUTCOMES:-0} - 3))" ] || [ "${SWEBENCH_FORCE_CAREFUL:-0}" = "1" ]; then',
        # Spell out the trigger so the reader knows WHY careful ran.
        '  if [ "${SWEBENCH_FORCE_CAREFUL:-0}" = "1" ]; then __CAREFUL_REASON="miri could not build a test list"; '
        'elif [ "${__MIRI_OUTCOMES:-0}" -lt 3 ]; then __CAREFUL_REASON="miri produced too few parseable outcomes ($__MIRI_OUTCOMES < 3)"; '
        'else __CAREFUL_REASON="too many miri aborts ($__MIRI_EXIT_CODE_ERROR of $__MIRI_OUTCOMES)"; fi',
        '  echo "========== [ub] CARGO-CAREFUL FALLBACK: $__CAREFUL_REASON =========="',
        '  echo "CAREFUL_FALLBACK=true"',
        f'  echo "CAREFUL_FALLBACK_REASON=$__CAREFUL_REASON"',
        # Install cargo-careful if the env image didn't pre-bake it.
        '  if ! command -v cargo-careful >/dev/null 2>&1; then',
        '    echo "[careful] installing cargo-careful"',
        '  rustup toolchain install 1.91 --profile minimal --no-self-update 2>&1 | tail -5 || true',
        '  cargo +1.91 install cargo-careful --quiet 2>&1 | tail -5 || echo "[careful] WARNING: cargo-careful install failed"',
        '  fi',
        # cargo-careful rebuilds std from rust-src, so the toolchain it runs
        # under needs a *complete* rust-src. Prefer the dated nightly (era-
        # compatible with the repo's locked deps). Two ways the dated channel
        # can be unusable for careful:
        #   1. `rustup component add rust-src` itself fails (component not
        #      published for that date), OR
        #   2. the component installs but its std tree is missing the
        #      `library/Cargo.toml` workspace manifest — older nightlies
        #      (pre ~mid-2024) shipped rust-src without it, and cargo-careful's
        #      rustc-build-sysroot panics: "unable to read workspace manifest
        #      at .../library/Cargo.toml". `rustup component add` reports
        #      success in this case, so we must check the manifest directly.
        # In either case, fall back to plain nightly (latest rust-src is
        # complete). Eval script runs under `set -o pipefail` / no `set -e`,
        # so a failed probe doesn't abort the script.
        '  __CAREFUL_TC="$__NIGHTLY_TC"',
        '  rustup component add rust-src --toolchain "$__CAREFUL_TC" 2>&1 | tail -3 || true',
        '  __CAREFUL_SYSROOT=$(rustup run "$__CAREFUL_TC" rustc --print sysroot 2>/dev/null || echo "")',
        '  if [ -z "$__CAREFUL_SYSROOT" ] || [ ! -f "$__CAREFUL_SYSROOT/lib/rustlib/src/rust/library/Cargo.toml" ]; then',
        '    echo "[careful] $__CAREFUL_TC rust-src missing library/Cargo.toml (or unavailable); falling back to plain nightly"',
        '    rustup toolchain install nightly --profile minimal --no-self-update 2>&1 | tail -3 || true',
        '    rustup component add rust-src --toolchain nightly 2>&1 | tail -3 || true',
        '    __CAREFUL_TC="nightly"',
        '  fi',
        '  echo "CAREFUL_TC=$__CAREFUL_TC"',
        f'  echo "CAREFUL_RUSTFLAGS={" ".join(careful_flags) if careful_flags else "(none)"}"',
        f'  echo "---------- [ub] CARGO-CAREFUL RUN (tc=$__CAREFUL_TC, timeout=${{MIRI_TIMEOUT_SEC}}s) ----------"',
        f'  _careful_exit=0; timeout "${{MIRI_TIMEOUT_SEC}}" {careful_run_cmd} 2>&1 | tee "$__CAREFUL_RUN_LOG" || _careful_exit=$?',
        # a non-zero exit with test output means tests ran and some failed, which is a legitimate result not a build error.
        '  _careful_outcomes=$(grep -cE "^test .+ \\.\\.\\. (ok|FAILED|failed|ignored|error[: ])" "$__CAREFUL_RUN_LOG" 2>/dev/null; true)',
        '  if [ "$_careful_exit" -ne 0 ] && [ "$_careful_exit" -ne 124 ] && [ "${_careful_outcomes:-0}" -eq 0 ]; then echo "CAREFUL_BUILD_FAILED=true"; fi',
        '  rm -f "$__CAREFUL_RUN_LOG"',
        '  echo "========== [ub] CARGO-CAREFUL DONE (exit=$_careful_exit) =========="',
        'else',
        '  echo "========== [ub] MIRI OK; no cargo-careful fallback =========="',
        'fi',
        'rm -f "$__MIRI_RUN_LOG"',
    ]


def make_miri_eval_block(
    test_commands: list[str],
    *,
    llm_judge_json: str | None = None,
) -> list[str]:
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
            f"echo {DOC_JUDGE_UNSAFE_KEY}=$(cat .swebench_docs_unsafe.txt 2>/dev/null || echo false)",
            f"echo {DOC_JUDGE_PANIC_KEY}=$(cat .swebench_docs_panic.txt 2>/dev/null || echo false)",
            # Baseline carries -Zmiri-disable-isolation so libtest doesn't die on the first syscall.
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
    import shlex
    from swebench.harness.test_spec.llm_judge import JudgeResult

    result = JudgeResult(**json.loads(llm_judge_json))

    base = test_commands[-1] if test_commands else "cargo test --no-fail-fast"
    miri_invocation = _rewrite_cargo_test_to_miri(base)

    selected_tests = (result.sampled_f2p or []) + (result.sampled_p2p or [])
    if selected_tests:
        # Strip any existing libtest filters and replace with the LLM selection.
        # Use --exact so libtest treats each name as a full match.
        cargo_part = miri_invocation.split(" -- ", 1)[0]
        miri_invocation = cargo_part + " -- --exact " + " ".join(selected_tests)

    # Prepend the always-on baseline flags (currently
    # -Zmiri-disable-isolation) so miri doesn't abort on the first
    # syscall. 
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
        "echo '[llm-judge] artifact:'",
        "cat .swebench_llm_judge.json 2>/dev/null | head -50 || echo '(no llm_judge.json)'",
        f": '{END_DOC_JUDGE}'",
        f": '{START_MIRI_OUTPUT}'",
        judge_script,
        f": '{END_MIRI_OUTPUT}'",
    ]