import os
from typing import Any

from swebench.harness.constants import (
    APPLY_PATCH_FAIL,
    DOC_JUDGE_PANIC_KEY,
    DOC_JUDGE_UNSAFE_KEY,
    END_DOC_JUDGE,
    END_MIRI_OUTPUT,
    END_TEST_OUTPUT,
    FAIL_ONLY_REPOS,
    FAIL_TO_FAIL,
    FAIL_TO_PASS,
    KEY_INSTANCE_ID,
    KEY_PREDICTION,
    MAP_REPO_VERSION_TO_SPECS,
    PASS_TO_FAIL,
    PASS_TO_PASS,
    RESET_FAILED,
    START_DOC_JUDGE,
    START_MIRI_OUTPUT,
    START_TEST_OUTPUT,
    TESTS_ERROR,
    TESTS_TIMEOUT,
    EvalType,
    ResolvedStatus,
    TestStatus,
)
from swebench.harness.test_spec.test_spec import TestSpec
from swebench.harness.log_parsers import MAP_REPO_TO_PARSER


# MARK: UB-testing log helpers


def get_ub_log_eval(test_spec: TestSpec, log_fp: str) -> dict | None:
    """Extract the ub_testing/Miri block from a per-instance log file.

    Returns None when the markers aren't present (normal run, no
    --ub_testing). Otherwise returns:

        {
          "judge": {
            "judge_type": "naive" | "llm",
            "miri_flags": str,
            "careful_fallback": bool,
            "careful_rustflags": str,
            "careful_build_failed": bool,
          },
          "miri_tests_status": {test_name: TestStatus.value, ...},
          "miri_invocation_succeeded": bool,
          "ub_summary": {              # legible roll-up of what actually ran
            "tool": "miri" | "careful" | "none",
            "miri_outcomes": int,      # parseable libtest lines miri emitted
            "miri_aborts": int,        # miri "test failed with exit code 1"
            "careful_fallback": bool,
            "careful_build_failed": bool,
            "careful_reason": str,     # why the fallback fired (if it did)
            "n_passed": int,
            "n_failed": int,
            "n_total": int,
            "text": str,               # one-line human summary
          },
        }

    The `ub_summary` block exists so the fallback story is legible at a
    glance — which tool's results are authoritative for this instance,
    why a fallback fired, and how many tests passed/failed — without
    grepping the raw test_output.txt where miri's abort spew and
    cargo-careful's output run together.
    """
    try:
        with open(log_fp) as f:
            content = f.read()
    except OSError:
        return None
    if START_MIRI_OUTPUT not in content or END_MIRI_OUTPUT not in content:
        return None

    miri_section = content.split(START_MIRI_OUTPUT, 1)[1].split(END_MIRI_OUTPUT, 1)[0]

    judge: dict = {
        "judge_type": "naive",
        "miri_flags": "",
        "careful_fallback": False,
        "careful_rustflags": "",
        "careful_build_failed": False,
        "careful_tc": "",
    }
    miri_invocation_succeeded: bool | None = None  # None = marker absent (old log)
    miri_outcomes = 0
    miri_aborts = 0
    careful_reason = ""

    def _parse_int(raw: str) -> int:
        try:
            return int(raw.strip())
        except (ValueError, AttributeError):
            return 0

    for line in miri_section.splitlines():
        s = line.strip()
        if s.startswith("LLM_JUDGE_ACTIVE="):
            if s.split("=", 1)[1].strip().lower() == "true":
                judge["judge_type"] = "llm"
        elif s.startswith(f"{DOC_JUDGE_UNSAFE_KEY}="):
            judge["unsafe"] = s.split("=", 1)[1].strip().lower() == "true"
        elif s.startswith(f"{DOC_JUDGE_PANIC_KEY}="):
            judge["panic"] = s.split("=", 1)[1].strip().lower() == "true"
        elif s.startswith("MIRI_FLAGS_RESOLVED="):
            judge["miri_flags"] = s.split("=", 1)[1].strip().strip('"').strip("'")
        elif s.startswith("MIRI_OUTCOME_COUNT="):
            miri_outcomes = _parse_int(s.split("=", 1)[1])
        elif s.startswith("MIRI_EXIT_CODE_FAIL_COUNT="):
            miri_aborts = _parse_int(s.split("=", 1)[1])
        elif s.startswith("CAREFUL_FALLBACK_REASON="):
            careful_reason = s.split("=", 1)[1].strip()
        elif s.startswith("CAREFUL_FALLBACK="):
            if s.split("=", 1)[1].strip().lower() == "true":
                judge["careful_fallback"] = True
        elif s.startswith("CAREFUL_TC="):
            judge["careful_tc"] = s.split("=", 1)[1].strip()
        elif s.startswith("CAREFUL_RUSTFLAGS="):
            val = s.split("=", 1)[1].strip()
            judge["careful_rustflags"] = "" if val == "(none)" else val
        elif s.startswith("CAREFUL_BUILD_FAILED="):
            if s.split("=", 1)[1].strip().lower() == "true":
                judge["careful_build_failed"] = True
        elif s.startswith("MIRI_INVOCATION_SUCCEEDED="):
            miri_invocation_succeeded = s.split("=", 1)[1].strip().lower() == "true"

    parser = MAP_REPO_TO_PARSER.get(test_spec.repo)
    miri_status = parser(miri_section, test_spec) if parser else {}

    if judge["careful_fallback"] and "CAREFUL_FALLBACK=true" in miri_section:
        careful_section = miri_section.split("CAREFUL_FALLBACK=true", 1)[1]
        careful_status = parser(careful_section, test_spec) if parser else {}
        # Keep a test's status from the combined parse only if careful confirmed
        # it (either pass or fail). Miri-only FAILEDs (aborts) are discarded.
        miri_status = {
            test: status
            for test, status in miri_status.items()
            if test in careful_status or status != TestStatus.FAILED.value
        }
        # Careful results take precedence for any test it covered.
        miri_status.update(careful_status)

    # Prefer the explicit marker emitted by the eval script.
    if miri_invocation_succeeded is None:
        miri_invocation_succeeded = bool(miri_status)

    ub_summary = _build_ub_summary(
        miri_status=miri_status,
        careful_fallback=judge["careful_fallback"],
        careful_build_failed=judge["careful_build_failed"],
        careful_reason=careful_reason,
        miri_outcomes=miri_outcomes,
        miri_aborts=miri_aborts,
    )

    return {
        "judge": judge,
        "miri_tests_status": miri_status,
        "miri_invocation_succeeded": miri_invocation_succeeded,
        "ub_summary": ub_summary,
    }


def _build_ub_summary(
    *,
    miri_status: dict[str, str],
    careful_fallback: bool,
    careful_build_failed: bool,
    careful_reason: str,
    miri_outcomes: int,
    miri_aborts: int,
) -> dict:
    """Roll the raw UB markers + parsed status into a legible summary.

    `tool` records which runner's results are authoritative for this
    instance: "careful" when the fallback fired and produced a status
    map, "miri" when miri's own run sufficed, "none" when neither
    produced parseable results.
    """
    n_passed = sum(
        1 for v in miri_status.values()
        if v in (TestStatus.PASSED.value, TestStatus.XFAIL.value)
    )
    n_total = len(miri_status)
    n_failed = n_total - n_passed

    if not n_total:
        tool = "none"
    elif careful_fallback:
        tool = "careful"
    else:
        tool = "miri"

    if tool == "miri":
        text = (
            f"miri: {n_total} test(s) ran ({n_passed} pass / {n_failed} fail)"
        )
    elif tool == "careful":
        reason = careful_reason or f"miri produced {miri_outcomes} parseable outcome(s)"
        if careful_build_failed:
            text = (
                f"miri insufficient ({reason}); cargo-careful fallback FAILED "
                f"to build/run — no UB results for this instance"
            )
        else:
            text = (
                f"miri insufficient ({reason}); cargo-careful fallback ran "
                f"{n_total} test(s) ({n_passed} pass / {n_failed} fail)"
            )
    else:  # none
        if careful_build_failed:
            text = "miri insufficient and cargo-careful fallback failed to build — no UB results"
        else:
            text = "no parseable UB test outcomes from miri or cargo-careful"

    return {
        "tool": tool,
        "miri_outcomes": miri_outcomes,
        "miri_aborts": miri_aborts,
        "careful_fallback": careful_fallback,
        "careful_build_failed": careful_build_failed,
        "careful_reason": careful_reason,
        "n_passed": n_passed,
        "n_failed": n_failed,
        "n_total": n_total,
        "text": text,
    }


# MARK: Utility functions
def test_passed(case: str, sm: dict[str, str]) -> bool:
    return case in sm and sm[case] in [TestStatus.PASSED.value, TestStatus.XFAIL.value]


def test_failed(case: str, sm: dict[str, str]) -> bool:
    return case not in sm or sm[case] in [
        TestStatus.FAILED.value,
        TestStatus.ERROR.value,
    ]


# MARK: Evaluation report functions
def get_logs_eval(test_spec: TestSpec, log_fp: str) -> tuple[dict[str, str], bool]:
    """
    Retrieve evaluation results for a task instance from its corresponding log file

    Args:
        log_fp (str): path to log file
    Returns:
        bool: whether the patch applied successfully
        dict: status map

    TODO(john-b-yang): Check this is working properly...
    """
    repo = test_spec.repo
    version = test_spec.version
    log_parser = MAP_REPO_TO_PARSER[repo]
    repo_specs = MAP_REPO_VERSION_TO_SPECS[repo]
    instance_suffix = test_spec.instance_id.rsplit("-", 1)[-1] if "-" in test_spec.instance_id else None
    if instance_suffix in repo_specs:
        specs = repo_specs[instance_suffix]
    elif version in repo_specs:
        specs = repo_specs[version]
    else:
        specs = repo_specs[None]
    test_cmd = specs["test_cmd"]
    if isinstance(test_cmd, list):
        test_cmd = test_cmd[-1]

    test_output_fp = os.path.join(os.path.dirname(log_fp), "test_output.txt")

    with open(log_fp) as f:
        content = f.read()
        # TODO fix constant here
        bad_codes = list(
            filter(
                lambda x: x in content,
                [
                    APPLY_PATCH_FAIL,
                    RESET_FAILED,
                    TESTS_ERROR,
                    TESTS_TIMEOUT,
                ],
            )
        )
        if bad_codes:
            return {}, False
        elif not (START_TEST_OUTPUT in content and END_TEST_OUTPUT in content):
            # Fall back to the separate test output file when log is truncated.
            if os.path.exists(test_output_fp):
                with open(test_output_fp) as test_f:
                    test_content = test_f.read()
                status_map = log_parser(test_content, test_spec)
                return status_map, True
            # Test patch did not apply (should not happen at all)
            return {}, False

        # Get status map of evaluation results
        test_content = content.split(START_TEST_OUTPUT)[1].split(END_TEST_OUTPUT)[0]

        # Try parsing the content between markers first
        status_map = log_parser(test_content, test_spec)

        # If no test results found between markers (common in Modal environment),
        # try parsing the entire log content as fallback
        if not status_map:
            # Look for pytest output patterns in the entire log content
            # This handles cases where pytest output goes to stderr and isn't captured between markers
            status_map = log_parser(content, test_spec)
        if not status_map and os.path.exists(test_output_fp):
            with open(test_output_fp) as test_f:
                test_content = test_f.read()
            status_map = log_parser(test_content, test_spec)

        return status_map, True


def get_eval_tests_report(
    eval_status_map: dict[str, str],
    gold_results: dict[str, str],
    calculate_to_fail: bool = False,
    eval_type: EvalType = EvalType.PASS_AND_FAIL,
) -> dict[str, dict[str, list[str]]]:
    """
    Create a report based on failure/pass change from gold results to eval results.

    Args:
        eval_sm (dict): evaluation status map
        gold_results (dict): gold results
        calculate_to_fail (bool): whether to calculate metrics for "x to fail" tests
    Returns:
        report (dict): report of metrics

    Metric Definitions (Gold Result Pair + Eval Result):
    - Fail-Pass (F2P) + P: Success (Resolution)
    - Pass-Pass (P2P) + P: Success (Maintenance)
    - Fail-Pass (F2P) + F: Failure
    - Pass-Pass (P2P) + F: Failure

    Miscellaneous Definitions
    - Fail-Fail (F2F) + F: Failure Maintenance
    - Pass-Fail (P2F) + F: Not considered
    - Fail-Fail (F2F) + P: Success (Extra Credit)
    - Pass-Fail (P2F) + P: Not considered
    """

    def check_pass_and_fail(test_case, eval_status_map, success, failed):
        if eval_status_map.get(test_case) == TestStatus.ERROR.value:
            # Miri could not evaluate this test (unsupported FFI/extern static).
            # Exclude from both success and failure so it doesn't affect scoring.
            return
        if test_passed(test_case, eval_status_map):
            # Assume silent success for now (test case not in eval_sm)
            success.append(test_case)
        elif test_failed(test_case, eval_status_map):
            failed.append(test_case)

    def check_fail_only(test_case, eval_status_map, success, failed):
        if eval_status_map.get(test_case) == TestStatus.ERROR.value:
            return
        if (
            test_case in eval_status_map
            and eval_status_map[test_case] == TestStatus.FAILED.value
        ):
            failed.append(test_case)
        else:
            success.append(test_case)

    check_test_case = (
        check_pass_and_fail if eval_type == EvalType.PASS_AND_FAIL else check_fail_only
    )

    # Calculate resolution metrics
    f2p_success = []
    f2p_failure = []
    for test_case in gold_results[FAIL_TO_PASS]:
        check_test_case(test_case, eval_status_map, f2p_success, f2p_failure)

    # Calculate maintenance metrics
    p2p_success = []
    p2p_failure = []
    for test_case in gold_results[PASS_TO_PASS]:
        check_test_case(test_case, eval_status_map, p2p_success, p2p_failure)

    results = {
        FAIL_TO_PASS: {
            "success": f2p_success,
            "failure": f2p_failure,
        },
        PASS_TO_PASS: {
            "success": p2p_success,
            "failure": p2p_failure,
        },
    }

    f2f_success = []
    f2f_failure = []
    p2f_success = []
    p2f_failure = []
    if calculate_to_fail:
        # Calculate "extra credit" metrics
        for test_case in gold_results[FAIL_TO_FAIL]:
            check_test_case(test_case, eval_status_map, f2f_success, f2f_failure)

        # Calculate not considered metrics
        for test_case in gold_results[PASS_TO_FAIL]:
            check_test_case(test_case, eval_status_map, p2f_success, p2f_failure)

    results.update(
        {
            FAIL_TO_FAIL: {
                "success": f2f_success,
                "failure": f2f_failure,
            },
            PASS_TO_FAIL: {
                "success": p2f_success,
                "failure": p2f_failure,
            },
        }
    )
    return results


def compute_fail_to_pass(report: dict[str, dict[str, Any]]) -> float:
    """
    Compute fail-to-pass metric. Accepts single report as argument.
    """
    total = len(report[FAIL_TO_PASS]["success"]) + len(report[FAIL_TO_PASS]["failure"])
    if total == 0:
        return 1
    return len(report[FAIL_TO_PASS]["success"]) / total


def compute_pass_to_pass(report: dict[str, dict[str, Any]]) -> float:
    """
    Compute pass-to-pass metric. Accepts single report as argument.
    """
    total = len(report[PASS_TO_PASS]["success"]) + len(report[PASS_TO_PASS]["failure"])
    if total == 0:
        # TODO: Don't factor in p2p metrics
        return 1
    return len(report[PASS_TO_PASS]["success"]) / total


def get_resolution_status(report: dict[str, dict[str, Any]]) -> str:
    """
    Determine resolved status of an evaluation instance

    Criteria:
        - If fail-to-pass (Resolution) = 1 and pass-to-pass (Maintenance) = 1 -> FULL
        - If (fail-to-pass (Resolution) < 1 and > 0) and pass-to-pass (Maintenance) = 1 -> PARTIAL
        - Otherwise -> NO
    """
    f2p = compute_fail_to_pass(report)
    p2p = compute_pass_to_pass(report)

    if f2p == 1 and p2p == 1:
        return ResolvedStatus.FULL.value
    elif f2p < 1 and f2p > 0 and p2p == 1:
        return ResolvedStatus.PARTIAL.value
    else:
        return ResolvedStatus.NO.value


def get_eval_report(
    test_spec: TestSpec,
    prediction: dict[str, str],
    test_log_path: str,
    include_tests_status: bool,
) -> dict[str, Any]:
    """
    Generate a report of model evaluation results from a prediction, task instance,
    and evaluation log.

    Args:
        test_spec (dict): test spec containing keys "instance_id", "FAIL_TO_PASS", and "PASS_TO_PASS"
        prediction (dict): prediction containing keys "instance_id", "model_name_or_path", and "model_patch"
        log_path (str): path to evaluation log
        include_tests_status (bool): whether to include the status of each test in the returned report
    Returns:
        report (dict): report of metrics
    """
    report_map = {}

    instance_id = prediction[KEY_INSTANCE_ID]
    report_map[instance_id] = {
        "patch_is_None": False,
        "patch_exists": False,
        "patch_successfully_applied": False,
        "resolved": False,
    }

    # Check if the model patch exists
    if prediction[KEY_PREDICTION] is None:
        report_map[instance_id]["patch_is_None"] = True
        return report_map
    report_map[instance_id]["patch_exists"] = True

    # Get evaluation logs
    eval_status_map, found = get_logs_eval(test_spec, test_log_path)

    if not found:
        return report_map
    report_map[instance_id]["patch_successfully_applied"] = True

    eval_ref = {
        KEY_INSTANCE_ID: test_spec.instance_id,
        FAIL_TO_PASS: test_spec.FAIL_TO_PASS,
        PASS_TO_PASS: test_spec.PASS_TO_PASS,
    }

    eval_type = (
        EvalType.FAIL_ONLY
        if test_spec.repo in FAIL_ONLY_REPOS
        else EvalType.PASS_AND_FAIL
    )

    report = get_eval_tests_report(eval_status_map, eval_ref, eval_type=eval_type)
    if get_resolution_status(report) == ResolvedStatus.FULL.value:
        report_map[instance_id]["resolved"] = True

    if include_tests_status:
        report_map[instance_id]["tests_status"] = report  # type: ignore

    return report_map
