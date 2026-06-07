import re

from swebench.harness.constants import TestStatus
from swebench.harness.test_spec.test_spec import TestSpec


_DOCTEST_ALIAS_RE = re.compile(
    r"^(?P<path>[^\s].*?)\s-\s(?:(?P<name>.+?)\s)?\(line\s(?P<line>\d+)\)"
    r"(?P<compile>\s-\scompile(?:\s+fail)?)?$"
)

_DOCTEST_PATH_PREFIX_RE = re.compile(r"^(?P<prefix>[^/]+)/(src|tests|examples)/")


def _normalize_doctest_name(name: str) -> str:
    """Strip generic parameters and lifetimes from doctest names."""
    # Remove generic parameter lists like <'a,T> or <Query, Mutation, Subscription>.
    name = re.sub(r"<[^>]*>", "", name)
    # Remove lifetime annotations like <'a> that might remain after stripping.
    name = re.sub(r"\b'a\b", "", name)
    return name


def _normalize_doctest_generic_spacing(name: str) -> str:
    """Normalize whitespace after commas inside generic parameter lists."""
    def _fix_generics(match: re.Match[str]) -> str:
        inner = match.group(1)
        inner = re.sub(r",(?!\s)", ", ", inner)
        return f"<{inner}>"

    return re.sub(r"<([^>]*)>", _fix_generics, name)


def _doctest_path_aliases(path: str) -> set[str]:
    """Return path aliases for doctest names.

    Cargo sometimes prefixes doctest paths with the crate directory (e.g.
    "axum/src/lib.rs") while expected lists store "src/lib.rs". Add both.
    """
    aliases = {path}
    if _DOCTEST_PATH_PREFIX_RE.match(path):
        _, stripped = path.split("/", 1)
        aliases.add(stripped)
    return aliases


def _doctest_alias_keys(path: str, name: str) -> set[str]:
    """Build alias keys for doctest names without line numbers."""
    if not name:
        return {f"{path_alias} -" for path_alias in _doctest_path_aliases(path)}

    spaced_name = _normalize_doctest_generic_spacing(name)
    normalized_name = _normalize_doctest_name(name)

    keys = set()
    for path_alias in _doctest_path_aliases(path):
        keys.update(
            {
                f"{path_alias} - {name}",
                f"{path_alias} - {spaced_name}",
                f"{path_alias} - {normalized_name}",
            }
        )

    if "::" in name:
        short_name = name.rsplit("::", 1)[-1]
        spaced_short_name = _normalize_doctest_generic_spacing(short_name)
        normalized_short_name = _normalize_doctest_name(short_name)
        keys.update(
            {
                f"{path} - {short_name}",
                f"{path} - {spaced_short_name}",
                f"{path} - {normalized_short_name}",
            }
        )

    return keys


def _build_doctest_expected_map(test_spec: TestSpec) -> dict[str, set[str]]:
    """Index expected doctest names by normalized keys for line-insensitive matching."""
    expected_map: dict[str, set[str]] = {}
    expected_tests = []
    expected_tests.extend(getattr(test_spec, "FAIL_TO_PASS", []) or [])
    expected_tests.extend(getattr(test_spec, "PASS_TO_PASS", []) or [])

    for test_name in expected_tests:
        match = _DOCTEST_ALIAS_RE.match(test_name)
        if not match:
            continue

        path = match.group("path")
        name = match.group("name")
        for key in _doctest_alias_keys(path, name):
            expected_map.setdefault(key, set()).add(test_name)

    return expected_map


def _add_doctest_aliases(
    test_status_map: dict[str, str],
    test_name: str,
    status: str,
    expected_map: dict[str, set[str]] | None = None,
) -> None:
    """Add doctest aliases for cases with module-qualified names.

    Cargo emits doctest names like "path - module::item (line N)". Some
    datasets store them as "path - item (line N)". Add a short alias when
    the doctest name contains module paths so both match.
    """
    match = _DOCTEST_ALIAS_RE.match(test_name)
    if not match:
        return

    path = match.group("path")
    full_name = match.group("name") or ""
    suffix = " - compile" if match.group("compile") else ""

    spaced_full_name = _normalize_doctest_generic_spacing(full_name) if full_name else ""
    normalized_full_name = _normalize_doctest_name(full_name) if full_name else ""

    def _format_doctest(path_alias: str, name: str, include_suffix: bool) -> str:
        suffix_part = suffix if include_suffix else ""
        if name:
            return f"{path_alias} - {name} (line {match.group('line')}){suffix_part}"
        return f"{path_alias} - (line {match.group('line')}){suffix_part}"

    aliases = set()
    for path_alias in _doctest_path_aliases(path):
        aliases.add(_format_doctest(path_alias, full_name, True))
        aliases.add(_format_doctest(path_alias, full_name, False))
        if spaced_full_name and spaced_full_name != full_name:
            aliases.add(_format_doctest(path_alias, spaced_full_name, True))
            aliases.add(_format_doctest(path_alias, spaced_full_name, False))
        if normalized_full_name and normalized_full_name not in {full_name, spaced_full_name}:
            aliases.add(_format_doctest(path_alias, normalized_full_name, True))
            aliases.add(_format_doctest(path_alias, normalized_full_name, False))

    if "::" in full_name:
        short_name = full_name.rsplit("::", 1)[-1]
        spaced_short_name = _normalize_doctest_generic_spacing(short_name)
        short_name = _normalize_doctest_name(short_name)
        for path_alias in _doctest_path_aliases(path):
            aliases.add(_format_doctest(path_alias, short_name, True))
            aliases.add(_format_doctest(path_alias, short_name, False))
            if spaced_short_name != short_name:
                aliases.add(_format_doctest(path_alias, spaced_short_name, True))
                aliases.add(_format_doctest(path_alias, spaced_short_name, False))

    if expected_map:
        for key in _doctest_alias_keys(path, full_name):
            for expected in expected_map.get(key, set()):
                aliases.add(expected)

    for alias in aliases:
        if alias not in test_status_map:
            test_status_map[alias] = status


def _expected_tests_set(test_spec: TestSpec) -> set[str]:
    tests: set[str] = set()
    tests.update(getattr(test_spec, "FAIL_TO_PASS", []) or [])
    tests.update(getattr(test_spec, "PASS_TO_PASS", []) or [])
    tests.update(getattr(test_spec, "FAIL_TO_FAIL", []) or [])
    tests.update(getattr(test_spec, "PASS_TO_FAIL", []) or [])
    return tests


def _add_expected_aliases(
    test_status_map: dict[str, str],
    test_name: str,
    status: str,
    expected_tests: set[str],
) -> None:
    """Add aliases that appear in expected tests (should-panic/internal-external)."""
    if not expected_tests:
        return

    candidates: set[str] = set()
    suffix = " - should panic"

    if test_name.endswith(suffix):
        base = test_name[: -len(suffix)]
        if base:
            candidates.add(base)
    else:
        candidates.add(f"{test_name}{suffix}")

    if "::internal::" in test_name:
        candidates.add(test_name.replace("::internal::", "::external::"))
    if "::external::" in test_name:
        candidates.add(test_name.replace("::external::", "::internal::"))

    for name in list(candidates):
        if name.endswith(suffix):
            base = name[: -len(suffix)]
            if base:
                candidates.add(base)
        else:
            candidates.add(f"{name}{suffix}")

    for candidate in candidates:
        if candidate in expected_tests and candidate not in test_status_map:
            test_status_map[candidate] = status


def parse_log_cargo(log: str, test_spec: TestSpec) -> dict[str, str]:
    """
    Args:
        log (str): log content
    Returns:
        dict: test case to test status mapping
    """
    test_status_map = {}
    expected_map = _build_doctest_expected_map(test_spec)
    expected_tests = _expected_tests_set(test_spec)

    passed_re = re.compile(r"^test (.+) \.\.\. ok$")
    # Match both plain "... failed/FAILED" (normal libtest) and
    # "... error: <message>" (miri aborts a test mid-run, e.g. unsupported
    # extern static like pidfd_spawnp). The latter never ends with bare
    # "error" so the old anchored pattern silently missed all miri aborts.
    failed_re = re.compile(r"^test (.+) \.\.\. (?:error[: ]|failed|FAILED)")
    panic_re = re.compile(r"^test (.+) \.\.\.An uncaught panic occurred:")
    skip_re = re.compile(r"^test (.+) \.\.\. ignored")
    # nextest output format: "PASS [ 1.23s] ( 3/10) binary::suite test::name"
    # The test name is the last whitespace-delimited token.
    nextest_passed_re = re.compile(r"^\s*PASS\s+\[.*?\]\s+\(\s*\d+/\d+\)\s+\S+\s+(\S+)")
    nextest_failed_re = re.compile(r"^\s*FAIL\s+\[.*?\]\s+\(\s*\d+/\d+\)\s+\S+\s+(\S+)")
    nextest_skip_re = re.compile(r"^\s*SKIP\s+\[.*?\]\s+\S+\s+(\S+)")

    for line in log.split("\n"):
        line = line.strip()

        passed_match = passed_re.match(line)
        if passed_match:
            name = passed_match.group(1)
            test_status_map[name] = TestStatus.PASSED.value
            _add_doctest_aliases(
                test_status_map, name, TestStatus.PASSED.value, expected_map
            )
            _add_expected_aliases(
                test_status_map, name, TestStatus.PASSED.value, expected_tests
            )
            continue

        failed_match = failed_re.match(line)
        if failed_match:
            name = failed_match.group(1)
            test_status_map[name] = TestStatus.FAILED.value
            _add_doctest_aliases(
                test_status_map, name, TestStatus.FAILED.value, expected_map
            )
            _add_expected_aliases(
                test_status_map, name, TestStatus.FAILED.value, expected_tests
            )
            continue

        panic_match = panic_re.match(line)
        if panic_match:
            name = panic_match.group(1)
            test_status_map[name] = TestStatus.FAILED.value
            _add_doctest_aliases(
                test_status_map, name, TestStatus.FAILED.value, expected_map
            )
            _add_expected_aliases(
                test_status_map, name, TestStatus.FAILED.value, expected_tests
            )
            continue

        skip_match = skip_re.match(line)
        if skip_match:
            name = skip_match.group(1)
            test_status_map[name] = TestStatus.SKIPPED.value
            _add_doctest_aliases(
                test_status_map, name, TestStatus.SKIPPED.value, expected_map
            )
            _add_expected_aliases(
                test_status_map, name, TestStatus.SKIPPED.value, expected_tests
            )
            continue

        nextest_passed_match = nextest_passed_re.match(line)
        if nextest_passed_match:
            name = nextest_passed_match.group(1)
            test_status_map[name] = TestStatus.PASSED.value
            _add_expected_aliases(test_status_map, name, TestStatus.PASSED.value, expected_tests)
            continue

        nextest_failed_match = nextest_failed_re.match(line)
        if nextest_failed_match:
            name = nextest_failed_match.group(1)
            test_status_map[name] = TestStatus.FAILED.value
            _add_expected_aliases(test_status_map, name, TestStatus.FAILED.value, expected_tests)
            continue

        nextest_skip_match = nextest_skip_re.match(line)
        if nextest_skip_match:
            name = nextest_skip_match.group(1)
            test_status_map[name] = TestStatus.SKIPPED.value
            _add_expected_aliases(test_status_map, name, TestStatus.SKIPPED.value, expected_tests)
            continue

    # Recode nextest FAILs that are miri aborts (unsupported FFI/extern statics)
    # as ERROR so grading treats them as "miri couldn't evaluate this" rather than
    # a real test failure. We detect them by looking for miri-abort signatures in
    # the inline stderr that nextest embeds after each FAIL block.
    _miri_abort_re = re.compile(
        r"(?:unsupported operation:|is not supported by Miri|Miri does not support)"
    )
    # nextest puts "note: inside `test_name`" in the backtrace for the top-level test fn.
    _nextest_note_re = re.compile(r"note: inside `([^`]+)`")
    if _miri_abort_re.search(log):
        # Collect all test names mentioned in miri-abort backtraces.
        miri_aborted: set[str] = set()
        in_abort_block = False
        for line in log.split("\n"):
            if _miri_abort_re.search(line):
                in_abort_block = True
            if in_abort_block:
                m = _nextest_note_re.search(line)
                if m:
                    miri_aborted.add(m.group(1))
                # Block ends at the blank line or next PASS/FAIL header.
                if re.match(r"^\s*(PASS|FAIL|SKIP)\s+\[", line):
                    in_abort_block = False
        for name in list(miri_aborted):
            if test_status_map.get(name) == TestStatus.FAILED.value:
                test_status_map[name] = TestStatus.ERROR.value

    return test_status_map


def parse_log_clap(log: str, test_spec: TestSpec) -> dict[str, str]:
    """
    Like parse_log_cargo but uses search() instead of match() to handle
    lines where the test result is not at the start (e.g. clap's output).
    """
    test_status_map = {}
    expected_map = _build_doctest_expected_map(test_spec)
    expected_tests = _expected_tests_set(test_spec)

    passed_re = re.compile(r"test (\S+) \.\.\. ok")
    failed_re = re.compile(r"test (\S+) \.\.\. (error|failed|FAILED)")
    panic_re = re.compile(r"test (\S+) \.\.\.An uncaught panic occurred:")
    skip_re = re.compile(r"test (\S+) \.\.\. ignored")

    for line in log.split("\n"):
        line = line.strip()

        passed_match = passed_re.search(line)
        if passed_match:
            name = passed_match.group(1)
            test_status_map[name] = TestStatus.PASSED.value
            _add_doctest_aliases(
                test_status_map, name, TestStatus.PASSED.value, expected_map
            )
            _add_expected_aliases(
                test_status_map, name, TestStatus.PASSED.value, expected_tests
            )
            continue

        failed_match = failed_re.search(line)
        if failed_match:
            name = failed_match.group(1)
            test_status_map[name] = TestStatus.FAILED.value
            _add_doctest_aliases(
                test_status_map, name, TestStatus.FAILED.value, expected_map
            )
            _add_expected_aliases(
                test_status_map, name, TestStatus.FAILED.value, expected_tests
            )
            continue

        panic_match = panic_re.search(line)
        if panic_match:
            name = panic_match.group(1)
            test_status_map[name] = TestStatus.FAILED.value
            _add_doctest_aliases(
                test_status_map, name, TestStatus.FAILED.value, expected_map
            )
            _add_expected_aliases(
                test_status_map, name, TestStatus.FAILED.value, expected_tests
            )
            continue

        skip_match = skip_re.search(line)
        if skip_match:
            name = skip_match.group(1)
            test_status_map[name] = TestStatus.SKIPPED.value
            _add_doctest_aliases(
                test_status_map, name, TestStatus.SKIPPED.value, expected_map
            )
            _add_expected_aliases(
                test_status_map, name, TestStatus.SKIPPED.value, expected_tests
            )
            continue

    return test_status_map


MAP_REPO_TO_PARSER_RUST = {
    # Original rscore-swe-bench repos
    "burntsushi/ripgrep": parse_log_cargo,
    "sharkdp/bat": parse_log_cargo,
    "astral-sh/ruff": parse_log_cargo,
    "tokio-rs/tokio": parse_log_cargo,
    "uutils/coreutils": parse_log_cargo,
    "nushell/nushell": parse_log_cargo,
    "tokio-rs/axum": parse_log_cargo,
    # From Rust-SWE-Bench
    "serde-rs/serde": parse_log_cargo,
    "dtolnay/proc-macro2": parse_log_cargo,
    "bitflags/bitflags": parse_log_cargo,
    "apache/arrow-rs": parse_log_cargo,
    "asterinas/asterinas": parse_log_cargo,
    "fermyon/spin": parse_log_cargo,
    "GuillaumeGomez/sysinfo": parse_log_cargo,
    "rust-lang/regex": parse_log_cargo,
    "dtolnay/syn": parse_log_cargo,
    "rayon-rs/rayon": parse_log_cargo,
    "indexmap-rs/indexmap": parse_log_cargo,
    "crossbeam-rs/crossbeam": parse_log_cargo,
    "rust-random/rand": parse_log_cargo,
    "rust-lang/log": parse_log_cargo,
    "hyperium/hyper": parse_log_cargo,
    "denoland/deno": parse_log_cargo,
    "clap-rs/clap": parse_log_clap,
    "async-graphql/async-graphql": parse_log_cargo,
    # Additional custom repos
    "aptos-labs/aptos-core": parse_log_cargo,
    "unicode-org/icu4x": parse_log_cargo,
    # rust-swe-bench wide-coverage additions. parse_log_cargo handles
    # standard libtest output; the only special case downstream is clap
    # (added above). Each entry mirrors a key in RUST_SWE_BENCH_SPECS so
    # the harness's repo-to-parser routing and repo-to-ext routing stay
    # in sync.
    "BurntSushi/ripgrep": parse_log_cargo,        # capital-B variant, distinct from lowercase above
    "ast-grep/ast-grep": parse_log_cargo,
    "axodotdev/cargo-dist": parse_log_cargo,
    "aya-rs/aya": parse_log_cargo,
    "bevyengine/bevy": parse_log_cargo,
    "bincode-org/bincode": parse_log_cargo,
    "biomejs/biome": parse_log_cargo,
    "boa-dev/boa": parse_log_cargo,
    "cargo-generate/cargo-generate": parse_log_cargo,
    "chronotope/chrono": parse_log_cargo,
    "dtolnay/async-trait": parse_log_cargo,
    "google/autocxx": parse_log_cargo,
    "imsnif/bandwhich": parse_log_cargo,
    "killercup/cargo-edit": parse_log_cargo,
    "mozilla/cbindgen": parse_log_cargo,
    "rcoh/angle-grinder": parse_log_cargo,
    "rinja-rs/askama": parse_log_cargo,
    "rust-fuzz/cargo-fuzz": parse_log_cargo,
    "rust-lang/cc-rs": parse_log_cargo,
    "rust-lang/chalk": parse_log_cargo,
    "sagiegurari/cargo-make": parse_log_cargo,
    "sharkdp/fd": parse_log_cargo,
    "starkware-libs/cairo": parse_log_cargo,
    "tokio-rs/bytes": parse_log_cargo,
    "tokio-rs/tracing": parse_log_cargo,
    "tracel-ai/burn": parse_log_cargo,
    # swe-bench-plus-plus Rust subset additions
    "0xMiden/miden-base": parse_log_cargo,
    "A2-ai/rv": parse_log_cargo,
    "AeneasVerif/charon": parse_log_cargo,
    "AmmarAbouZor/tui-journal": parse_log_cargo,
    "GothenburgBitFactory/taskchampion-sync-server": parse_log_cargo,
    "OpenZeppelin/stellar-contracts": parse_log_cargo,
    "Quantco/pixi-pack": parse_log_cargo,
    "amtep/tiger": parse_log_cargo,
    "bodo-run/yek": parse_log_cargo,
    "dtolnay/cxx": parse_log_cargo,
    "ducaale/xh": parse_log_cargo,
    "gleam-lang/gleam": parse_log_cargo,
    "hirosystems/clarinet": parse_log_cargo,
    "influxdata/influxdb": parse_log_cargo,
    "max-heller/mdbook-pandoc": parse_log_cargo,
    "rust-lang/cargo": parse_log_cargo,
    "rust-lang/mdBook": parse_log_cargo,
    "thomasschafer/scooter": parse_log_cargo,
    "zizmorcore/zizmor": parse_log_cargo,
}
