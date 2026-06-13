import hashlib
import json
import ast
import re

from dataclasses import dataclass
from typing import Any, Optional, Union, cast

from swebench.harness.constants import (
    DEFAULT_DOCKER_SPECS,
    KEY_INSTANCE_ID,
    LATEST,
    MAP_REPO_TO_EXT,
    MAP_REPO_VERSION_TO_SPECS,
    SWEbenchInstance,
)
from swebench.harness.dockerfiles import (
    get_dockerfile_base,
    get_dockerfile_env,
    get_dockerfile_instance,
)
from swebench.harness.test_spec.create_scripts import (
    make_repo_script_list,
    make_env_script_list,
    make_eval_script_list,
)


@dataclass
class TestSpec:
    """
    A dataclass that represents a test specification for a single instance of SWE-bench.
    """

    instance_id: str
    repo: str
    version: str
    repo_script_list: list[str]
    eval_script_list: list[str]
    env_script_list: list[str]
    arch: str
    FAIL_TO_PASS: list[str]
    PASS_TO_PASS: list[str]
    language: str
    docker_specs: dict
    namespace: Optional[str]
    base_image_tag: str = LATEST
    env_image_tag: str = LATEST
    instance_image_tag: str = LATEST
    documentation_info: str = None

    @property
    def setup_env_script(self):
        return (
            "\n".join(["#!/bin/bash", "set -euxo pipefail"] + self.env_script_list)
            + "\n"
        )

    @property
    def eval_script(self):
        return (
            "\n".join(["#!/bin/bash", "set -uxo pipefail"] + self.eval_script_list)
            + "\n"
        )
        # Don't exit early because we need to revert tests at the end

    @property
    def install_repo_script(self):
        return (
            "\n".join(["#!/bin/bash", "set -euxo pipefail"] + self.repo_script_list)
            + "\n"
        )

    @property
    def base_image_key(self):
        """
        If docker_specs are present, the base image key includes a hash of the specs.
        """
        if self.docker_specs != {}:
            hash_key = str(self.docker_specs)
            hash_object = hashlib.sha256()
            hash_object.update(hash_key.encode("utf-8"))
            hash_value = hash_object.hexdigest()
            val = hash_value[
                :10
            ]  # 10 characters is still likely to be unique given only a few base images will be created
            return f"sweb.base.{MAP_REPO_TO_EXT[self.repo]}.{self.arch}.{val}:{self.base_image_tag}"
        return (
            f"sweb.base.{MAP_REPO_TO_EXT[self.repo]}.{self.arch}:{self.base_image_tag}"
        )

    @property
    def env_image_key(self):
        """
        The key for the environment image is based on the hash of the environment script list,
        the docker_specs, and the env Dockerfile template body.

        Including the Dockerfile body matters when the template changes structurally (e.g.
        adding `COPY setup_env.sh + RUN bash setup_env.sh` like the Rust env Dockerfile did
        for ub_testing): the env_script_list itself can be unchanged but the resulting image
        differs, and without this the cached image is silently reused.

        Note that old images are not automatically deleted, so consider cleaning up old
        images periodically.
        """
        hash_key = str(self.env_script_list) + self.env_dockerfile
        if self.docker_specs != {}:
            hash_key += str(self.docker_specs)
        hash_object = hashlib.sha256()
        hash_object.update(hash_key.encode("utf-8"))
        hash_value = hash_object.hexdigest()
        val = hash_value[:22]  # 22 characters is still very likely to be unique
        return f"sweb.env.{MAP_REPO_TO_EXT[self.repo]}.{self.arch}.{val}:{self.env_image_tag}"

    @property
    def instance_image_key(self):
        key = f"sweb.eval.{self.arch}.{self.instance_id.lower()}:{self.instance_image_tag}"
        if self.is_remote_image:
            key = f"{self.namespace}/{key}".replace("__", "_1776_")
        return key

    @property
    def is_remote_image(self):
        return self.namespace is not None

    def get_instance_container_name(self, run_id=None):
        if not run_id:
            return f"sweb.eval.{self.instance_id}"
        return f"sweb.eval.{self.instance_id.lower()}.{run_id}"

    @property
    def base_dockerfile(self):
        return get_dockerfile_base(
            self.platform,
            self.arch,
            self.language,
            **{**DEFAULT_DOCKER_SPECS, **self.docker_specs},
        )

    @property
    def env_dockerfile(self):
        return get_dockerfile_env(
            self.platform,
            self.arch,
            self.language,
            self.base_image_key,
            **{**DEFAULT_DOCKER_SPECS, **self.docker_specs},
        )

    @property
    def instance_dockerfile(self):
        return get_dockerfile_instance(self.platform, self.language, self.env_image_key)

    @property
    def platform(self):
        if self.arch == "x86_64":
            return "linux/x86_64"
        elif self.arch == "arm64":
            return "linux/arm64/v8"
        else:
            raise ValueError(f"Invalid architecture: {self.arch}")


def get_test_specs_from_dataset(
    dataset: Union[list[SWEbenchInstance], list[TestSpec]],
    namespace: Optional[str] = None,
    instance_image_tag: str = LATEST,
    env_image_tag: str = LATEST,
    benchmark: Optional[str] = None,
    ub_testing: bool = False,
    ub_judge_artifacts_dir: Optional[str] = None,
) -> list[TestSpec]:
    """
    Idempotent function that converts a list of SWEbenchInstance objects to a list of TestSpec objects.
    """
    if isinstance(dataset[0], TestSpec):
        return cast(list[TestSpec], dataset)
    return list(
        map(
            lambda x: make_test_spec(
                x,
                namespace,
                instance_image_tag,
                env_image_tag,
                benchmark=benchmark,
                ub_testing=ub_testing,
                ub_judge_artifacts_dir=ub_judge_artifacts_dir,
            ),
            cast(list[SWEbenchInstance], dataset),
        )
    )


def make_test_spec(
    instance: SWEbenchInstance,
    namespace: Optional[str] = None,
    base_image_tag: str = LATEST,
    env_image_tag: str = LATEST,
    instance_image_tag: str = LATEST,
    arch: str = "x86_64",
    benchmark: Optional[str] = None,
    ub_testing: bool = False,
    ub_judge_artifacts_dir: Optional[str] = None,
) -> TestSpec:
    if isinstance(instance, TestSpec):
        return instance
    assert base_image_tag is not None, "base_image_tag cannot be None"
    assert env_image_tag is not None, "env_image_tag cannot be None"
    assert instance_image_tag is not None, "instance_image_tag cannot be None"
    instance_id = instance[KEY_INSTANCE_ID]
    instance_suffix = instance_id.rsplit("-", 1)[-1] if "-" in instance_id else None
    repo = instance["repo"]
    version = instance.get("version")
    base_commit = instance["base_commit"]
    problem_statement = instance.get("problem_statement")
    hints_text = instance.get("hints_text")  # Unused
    test_patch = instance["test_patch"]

    def _from_json_or_obj(key: str) -> Any:
        """If key points to string, load as JSON / Python literal / numpy repr."""
        if key not in instance:
            # If P2P, F2P keys not found, it's a validation instance
            return []
        val = instance[key]
        if not isinstance(val, str):
            return val
        # Detect numpy array repr ("['a'\n 'b'\n 'c']" — quoted strings
        # separated by whitespace, no commas). ast.literal_eval would
        # silently *concatenate* the adjacent string literals (Python's
        # implicit string-literal-adjacency rule), producing a single
        # smushed entry, so handle it before falling through to the
        # strict parsers.
        if re.search(r"['\"]\s+['\"]", val):
            matches = re.findall(
                r"'([^'\\]*(?:\\.[^'\\]*)*)'|\"([^\"\\]*(?:\\.[^\"\\]*)*)\"", val
            )
            return [a or b for a, b in matches if (a or b)]
        # Swe-bench ++ stores test arrays as Python list literals.
        for parser in (json.loads, ast.literal_eval):
            try:
                return parser(val)
            except Exception:
                continue
        return []

    pass_to_pass = _from_json_or_obj("PASS_TO_PASS")
    fail_to_pass = _from_json_or_obj("FAIL_TO_PASS")

    env_name = "testbed"
    repo_directory = f"/{env_name}"
    # Resolve repo specs: try benchmark-scoped lookup first, then the flat
    # merged map, then the generic rustbench fallback for unlisted repos.
    from swebench.harness.constants.rust import (
        MAP_BENCHMARK_REPO_VERSION_TO_SPECS_RUST,
        SPECS_RUSTBENCH_GENERIC,
    )
    _repo_specs = None
    if benchmark:
        _repo_specs = MAP_BENCHMARK_REPO_VERSION_TO_SPECS_RUST.get(benchmark, {}).get(repo)
    if _repo_specs is None:
        _repo_specs = MAP_REPO_VERSION_TO_SPECS.get(repo)
    if _repo_specs is None:
        _repo_specs = SPECS_RUSTBENCH_GENERIC
    if version in _repo_specs:
        specs = _repo_specs[version]
    elif instance_suffix in _repo_specs:
        specs = _repo_specs[instance_suffix]
    elif None in _repo_specs:
        specs = _repo_specs[None]
    else:
        specs = SPECS_RUSTBENCH_GENERIC[None]

    docker_specs = specs.get("docker_specs", {})

    # If the LLM-judge pipeline produced a per-instance JudgeResult for
    # this instance, load it now so both repo-setup (which copies it
    # into the testbed) and the eval-script (which reads the pinned
    # MIRI command back out) see the same content.
    llm_judge_json: Optional[str] = None
    if ub_judge_artifacts_dir:
        from swebench.harness.test_spec.llm_judge import read_sidecar
        result = read_sidecar(ub_judge_artifacts_dir, instance_id)
        if result is not None:
            llm_judge_json = result.to_json()

    repo_script_list = make_repo_script_list(
        specs, repo, repo_directory, base_commit, env_name, ub_testing,
        llm_judge_json=llm_judge_json,
    )
    env_script_list = make_env_script_list(instance, specs, env_name, ub_testing=ub_testing)
    # Propagate benchmark into a shallow instance copy so that get_test_cmds
    # (called inside make_eval_script_list) can apply the same benchmark-scoped
    # lookup without needing its own benchmark parameter.
    _instance_for_eval = {**instance, "benchmark": benchmark} if benchmark else instance
    eval_script_list, documentation_info = make_eval_script_list(
        _instance_for_eval,
        specs,
        env_name,
        repo_directory,
        base_commit,
        test_patch,
        ub_testing,
        llm_judge_json=llm_judge_json,
    )
    return TestSpec(
        instance_id=instance_id,
        repo=repo,
        env_script_list=env_script_list,
        repo_script_list=repo_script_list,
        eval_script_list=eval_script_list,
        version=version,
        arch=arch,
        FAIL_TO_PASS=fail_to_pass,
        PASS_TO_PASS=pass_to_pass,
        language=MAP_REPO_TO_EXT[repo],
        docker_specs=docker_specs,
        namespace=namespace,
        base_image_tag=base_image_tag,
        env_image_tag=env_image_tag,
        instance_image_tag=instance_image_tag,
        documentation_info=documentation_info,
    )
