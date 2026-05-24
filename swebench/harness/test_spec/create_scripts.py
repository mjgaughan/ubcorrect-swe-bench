from swebench.harness.constants import MAP_REPO_TO_EXT
from swebench.harness.test_spec.javascript import (
    make_eval_script_list_js,
)
from swebench.harness.test_spec.python import (
    make_repo_script_list_py,
    make_env_script_list_py,
    make_eval_script_list_py,
)
from swebench.harness.test_spec.utils import (
    make_env_script_list_common,
    make_eval_script_list_common,
    make_repo_script_list_common,
)


def make_repo_script_list(
    specs, repo, repo_directory, base_commit, env_name, ub_testing=False,
    *, llm_judge_json=None,
) -> list:
    """
    Create a list of bash commands to set up the repository for testing.
    This is the setup script for the instance image.

    llm_judge_json: optional JSON string containing the per-instance
    JudgeResult. When set, the rust path embeds it as
    `.swebench_llm_judge.json` in the testbed so the eval-script's Miri
    block can read the pinned MIRI command instead of running the
    naive in-container judge.
    """
    ext = MAP_REPO_TO_EXT[repo]
    if ext == "py":
        return make_repo_script_list_py(
            specs, repo, repo_directory, base_commit, env_name, ub_testing
        )
    # Common path (Rust et al.) — accepts the extra llm_judge_json kwarg.
    return make_repo_script_list_common(
        specs, repo, repo_directory, base_commit, env_name, ub_testing,
        llm_judge_json=llm_judge_json,
    )


def make_env_script_list(instance, specs, env_name, ub_testing=False) -> list:
    """
    Creates the list of commands to set up the environment for testing.
    This is the setup script for the environment image.
    """
    ext = MAP_REPO_TO_EXT[instance["repo"]]
    func = {
        "py": make_env_script_list_py,
    }.get(ext, make_env_script_list_common)
    # only the rust common impl supports ub_testing today
    if func is make_env_script_list_common:
        return func(instance, specs, env_name, ub_testing=ub_testing)
    return func(instance, specs, env_name)


def make_eval_script_list(
    instance, specs, env_name, repo_directory, base_commit, test_patch,
    ub_testing=False, *, llm_judge_json=None,
) -> tuple[list[str], None]:
    """
    Applies the test patch and runs the tests.

    llm_judge_json: optional JSON string for the per-instance JudgeResult.
    When set, the rust eval block reads the LLM-pinned MIRI command from
    `.swebench_llm_judge.json` (written into the testbed by the repo-setup
    step) instead of the naive substring-judge dispatch.
    """
    ext = MAP_REPO_TO_EXT[instance["repo"]]
    if ext == "js":
        return make_eval_script_list_js(
            instance, specs, env_name, repo_directory, base_commit, test_patch, ub_testing
        )
    if ext == "py":
        return make_eval_script_list_py(
            instance, specs, env_name, repo_directory, base_commit, test_patch, ub_testing
        )
    # Common (Rust) path takes the extra kwarg.
    return make_eval_script_list_common(
        instance, specs, env_name, repo_directory, base_commit, test_patch,
        ub_testing, llm_judge_json=llm_judge_json,
    )
