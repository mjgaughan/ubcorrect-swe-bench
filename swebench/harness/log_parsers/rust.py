import re

from swebench.harness.constants import TestStatus
from swebench.harness.test_spec.test_spec import TestSpec


_DOCTEST_ALIAS_RE = re.compile(
    r"^(?P<path>[^\s].*?)\s-\s(?P<name>.+?)\s\(line\s(?P<line>\d+)\)"
    r"(?P<compile>\s-\scompile)?$"
)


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


def _doctest_alias_keys(path: str, name: str) -> set[str]:
    """Build alias keys for doctest names without line numbers."""
    spaced_name = _normalize_doctest_generic_spacing(name)
    normalized_name = _normalize_doctest_name(name)

    keys = {
        f"{path} - {name}",
        f"{path} - {spaced_name}",
        f"{path} - {normalized_name}",
    }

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
    full_name = match.group("name")
    suffix = " - compile" if match.group("compile") else ""

    spaced_full_name = _normalize_doctest_generic_spacing(full_name)
    normalized_full_name = _normalize_doctest_name(full_name)

    aliases = {
        f"{path} - {full_name} (line {match.group('line')}){suffix}",
        f"{path} - {full_name} (line {match.group('line')})",
        f"{path} - {spaced_full_name} (line {match.group('line')}){suffix}",
        f"{path} - {spaced_full_name} (line {match.group('line')})",
        f"{path} - {normalized_full_name} (line {match.group('line')}){suffix}",
        f"{path} - {normalized_full_name} (line {match.group('line')})",
    }

    if "::" in full_name:
        short_name = full_name.rsplit("::", 1)[-1]
        spaced_short_name = _normalize_doctest_generic_spacing(short_name)
        short_name = _normalize_doctest_name(short_name)
        aliases.add(
            f"{path} - {short_name} (line {match.group('line')}){suffix}"
        )
        aliases.add(
            f"{path} - {short_name} (line {match.group('line')})"
        )
        aliases.add(
            f"{path} - {spaced_short_name} (line {match.group('line')}){suffix}"
        )
        aliases.add(
            f"{path} - {spaced_short_name} (line {match.group('line')})"
        )

    if expected_map:
        for key in _doctest_alias_keys(path, full_name):
            for expected in expected_map.get(key, set()):
                aliases.add(expected)

    for alias in aliases:
        if alias not in test_status_map:
            test_status_map[alias] = status


def parse_log_cargo(log: str, test_spec: TestSpec) -> dict[str, str]:
    """
    Args:
        log (str): log content
    Returns:
        dict: test case to test status mapping
    """
    test_status_map = {}
    expected_map = _build_doctest_expected_map(test_spec)

    passed_re = re.compile(r"^test (.+) \.\.\. ok$")
    failed_re = re.compile(r"^test (.+) \.\.\. (error|failed|FAILED)$")
    panic_re = re.compile(r"^test (.+) \.\.\.An uncaught panic occurred:")
    skip_re = re.compile(r"^test (.+) \.\.\. ignored$")

    for line in log.split("\n"):
        line = line.strip()

        passed_match = passed_re.match(line)
        if passed_match:
            name = passed_match.group(1)
            test_status_map[name] = TestStatus.PASSED.value
            _add_doctest_aliases(
                test_status_map, name, TestStatus.PASSED.value, expected_map
            )
            continue

        failed_match = failed_re.match(line)
        if failed_match:
            name = failed_match.group(1)
            test_status_map[name] = TestStatus.FAILED.value
            _add_doctest_aliases(
                test_status_map, name, TestStatus.FAILED.value, expected_map
            )
            continue

        panic_match = panic_re.match(line)
        if panic_match:
            name = panic_match.group(1)
            test_status_map[name] = TestStatus.FAILED.value
            _add_doctest_aliases(
                test_status_map, name, TestStatus.FAILED.value, expected_map
            )
            continue

        skip_match = skip_re.match(line)
        if skip_match:
            name = skip_match.group(1)
            test_status_map[name] = TestStatus.SKIPPED.value
            _add_doctest_aliases(
                test_status_map, name, TestStatus.SKIPPED.value, expected_map
            )
            continue

    return test_status_map


def parse_log_clap(log: str, test_spec: TestSpec) -> dict[str, str]:
    """
    Like parse_log_cargo but uses search() instead of match() to handle
    lines where the test result is not at the start (e.g. clap's output).
    """
    test_status_map = {}
    expected_map = _build_doctest_expected_map(test_spec)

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
            continue

        failed_match = failed_re.search(line)
        if failed_match:
            name = failed_match.group(1)
            test_status_map[name] = TestStatus.FAILED.value
            _add_doctest_aliases(
                test_status_map, name, TestStatus.FAILED.value, expected_map
            )
            continue

        panic_match = panic_re.search(line)
        if panic_match:
            name = panic_match.group(1)
            test_status_map[name] = TestStatus.FAILED.value
            _add_doctest_aliases(
                test_status_map, name, TestStatus.FAILED.value, expected_map
            )
            continue

        skip_match = skip_re.search(line)
        if skip_match:
            name = skip_match.group(1)
            test_status_map[name] = TestStatus.SKIPPED.value
            _add_doctest_aliases(
                test_status_map, name, TestStatus.SKIPPED.value, expected_map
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
}
