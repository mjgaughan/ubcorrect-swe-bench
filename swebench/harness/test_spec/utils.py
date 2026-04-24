import ast
import json
import shlex

from swebench.harness.constants import (
    END_TEST_OUTPUT,
    MAP_REPO_VERSION_TO_SPECS,
    MAP_REPO_TO_EXT,
    START_TEST_OUTPUT,
)
from swebench.harness.utils import get_modified_files


# MARK: Test Command Creation Functions


def get_test_cmds(instance) -> list:
    # Same fallback as make_test_spec for unmapped rustbench repos.
    _repo_specs = MAP_REPO_VERSION_TO_SPECS.get(instance["repo"])
    if _repo_specs is None:
        from swebench.harness.constants.rust import SPECS_RUSTBENCH_GENERIC
        _repo_specs = SPECS_RUSTBENCH_GENERIC
    version = instance.get("version", None)
    if instance_suffix in _repo_specs:
        spec = _repo_specs[instance_suffix]
    elif version in _repo_specs:
        spec = _repo_specs[version]
    else:
        spec = _repo_specs[None]
    test_cmd = spec["test_cmd"]
    return [test_cmd] if isinstance(test_cmd, str) else test_cmd


def _coerce_test_list(raw: list | str | None) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, str) and x]
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            try:
                parsed = ast.literal_eval(raw)
            except Exception:
                return []
        if isinstance(parsed, list):
            return [x for x in parsed if isinstance(x, str) and x]
    return []


def _build_strict_test_cmds(instance, base_cmd: str) -> list[str]:
    tests = []
    tests.extend(_coerce_test_list(instance.get("FAIL_TO_PASS")))
    tests.extend(_coerce_test_list(instance.get("PASS_TO_PASS")))
    seen = set()
    unique_tests = []
    for test_name in tests:
        if test_name not in seen:
            seen.add(test_name)
            unique_tests.append(test_name)

    if not unique_tests:
        return [base_cmd]

    return [f"{base_cmd} {shlex.quote(test_name)}" for test_name in unique_tests]


# MARK: Script Creation Functions


def make_repo_script_list_common(
    specs, repo, repo_directory, base_commit, env_name
) -> list:
    """
    Create a list of bash commands to set up the repository for testing.
    This is the setup script for the instance image.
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
    return setup_commands


def make_env_script_list_common(instance, specs, env_name) -> list:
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
    return reqs_commands


def make_eval_script_list_common(
    instance, specs, env_name, repo_directory, base_commit, test_patch
) -> list:
    """
    Applies the test patch and runs the tests.
    """
    HEREDOC_DELIMITER = "EOF_114329324912"
    test_files = get_modified_files(test_patch)
    # Reset test files to the state they should be in before the patch.
    if test_files:
        reset_tests_command = f"git checkout {base_commit} {' '.join(test_files)}"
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
        reset_tests_command,
    ]
    return eval_commands
