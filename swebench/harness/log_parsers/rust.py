import re

from swebench.harness.constants import TestStatus
from swebench.harness.test_spec.test_spec import TestSpec


def parse_log_cargo(log: str, test_spec: TestSpec) -> dict[str, str]:
    """
    Args:
        log (str): log content
    Returns:
        dict: test case to test status mapping
    """
    test_status_map = {}

    passed_re = re.compile(r"^test (.+) \.\.\. ok$")
    failed_re = re.compile(r"^test (.+) \.\.\. (error|failed|FAILED)$")
    panic_re = re.compile(r"^test (.+) \.\.\.An uncaught panic occurred:")
    skip_re = re.compile(r"^test (.+) \.\.\. ignored$")

    for line in log.split("\n"):
        line = line.strip()

        passed_match = passed_re.match(line)
        if passed_match:
            test_status_map[passed_match.group(1)] = TestStatus.PASSED.value
            continue

        failed_match = failed_re.match(line)
        if failed_match:
            test_status_map[failed_match.group(1)] = TestStatus.FAILED.value
            continue

        panic_match = panic_re.match(line)
        if panic_match:
            test_status_map[panic_match.group(1)] = TestStatus.FAILED.value
            continue

        skip_match = skip_re.match(line)
        if skip_match:
            test_status_map[skip_match.group(1)] = TestStatus.SKIPPED.value
            continue

    return test_status_map


def parse_log_clap(log: str, test_spec: TestSpec) -> dict[str, str]:
    """
    Like parse_log_cargo but uses search() instead of match() to handle
    lines where the test result is not at the start (e.g. clap's output).
    """
    test_status_map = {}

    passed_re = re.compile(r"test (\S+) \.\.\. ok")
    failed_re = re.compile(r"test (\S+) \.\.\. (error|failed|FAILED)")
    panic_re = re.compile(r"test (\S+) \.\.\.An uncaught panic occurred:")
    skip_re = re.compile(r"test (\S+) \.\.\. ignored")

    for line in log.split("\n"):
        line = line.strip()

        passed_match = passed_re.search(line)
        if passed_match:
            test_status_map[passed_match.group(1)] = TestStatus.PASSED.value
            continue

        failed_match = failed_re.search(line)
        if failed_match:
            test_status_map[failed_match.group(1)] = TestStatus.FAILED.value
            continue

        panic_match = panic_re.search(line)
        if panic_match:
            test_status_map[panic_match.group(1)] = TestStatus.FAILED.value
            continue

        skip_match = skip_re.search(line)
        if skip_match:
            test_status_map[skip_match.group(1)] = TestStatus.SKIPPED.value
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
