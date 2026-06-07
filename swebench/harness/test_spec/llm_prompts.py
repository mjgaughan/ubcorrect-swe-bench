"""Prompt templates, flag menus, and render/parse helpers for the LLM judge.

Separated from llm_judge.py so the prompt text and response parsers can be
read and edited without navigating the orchestration logic.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import tempfile

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Flag menus

# Only flags confirmed present
# in nightly-2024-05-17 (the oldest dated nightly the harness is likely to
# pin for recent-era instances).
MIRI_FLAGS: list[str] = [
    "-Zmiri-strict-provenance",
    "-Zmiri-symbolic-alignment-check",
    "-Zmiri-tree-borrows",
    "-Zmiri-deterministic-concurrency",
    "-Zmiri-preemption-rate=<rate>",
    "-Zmiri-num-cpus=<num>",
    "-Zmiri-seed=<num>",
    "-Zmiri-many-seeds=<from>..<to>",
    "-Zmiri-permissive-provenance",
    "-Zmiri-address-reuse-rate=<rate>",
    "-Zmiri-address-reuse-cross-thread-rate=<rate>",
    "-Zmiri-compare-exchange-weak-failure-rate=<rate>",
    "-Zmiri-track-alloc-accesses",
    "-Zmiri-track-alloc-id=<id>",
    "-Zmiri-track-pointer-tag=<tag>",
    "-Zmiri-track-weak-memory-loads",
    "-Zmiri-isolation-error=warn",
    "-Zmiri-report-progress=<blocks>",
    "-Zmiri-backtrace=<0|1|full>",
]

CAREFUL_FLAGS: list[str] = [
    "-Cdebug-assertions=on",
    "-Zextra-const-ub-checks",
    "-Zstrict-init-checks",
    "--cfg careful",
]

# ---------------------------------------------------------------------------
# Miri judge prompt templates

_SYSTEM = """You are an expert Rust programmer specializing in differential \
testing with the MIRI tool. You will first read project documentation, identifying \
project Rust semantics guidelines. Then your job is to pick a MIRI execution command that runs the \
project's existing test suite (or a targeted subset) under flags chosen to \
expose undefined behavior that (1) the project guidelines regulate \
and (2) the two patches below could plausibly differ on. 

Use Chain-of-Thought reasoning to complete these tasks.

The output must be runnable verbatim against a checked-out copy of the \
repo, with no extra setup beyond what the harness already provides \
(nightly toolchain installed, cargo on PATH, repo at the patch's base \
commit, model_patch applied).

HARD CONSTRAINTS — violating any of these will cause the run to fail entirely:

1. Do not add MIRIFLAGS or env vars to the command. The harness injects \
MIRI_FLAGS separately; put all Miri flags in the MIRI_FLAGS line only.

2. If the repo uses a custom global allocator (mimalloc, jemalloc, tcmalloc, \
etc.) you MUST disable it by passing the relevant Cargo feature flag, e.g. \
`--no-default-features` or `--features system-alloc`, so Miri does not \
crash on the allocator's FFI shim. Check the Cargo.toml features for a \
`system-alloc`, `mimalloc=false`, or similar toggle. If no such toggle \
exists, limit the test target to a crate that does not pull in the allocator.

Respond in exactly this format:

    SELECTED_F2P: test_name_a, test_name_b, test_name_c, ...
    SELECTED_P2P: test_name_x, test_name_y, test_name_z, ...
    MIRI_FLAGS: -Zfoo -Zbar ...
    MIRI_COMMAND: cargo +nightly miri test [args]
    RATIONALE: <one-paragraph CoT, <= 5 sentences>

SELECTED_F2P and SELECTED_P2P must each contain exactly 5 unique unit test names \
chosen from the lists provided by the user (no repeats!). Use the exact names as given — do not abbreviate \
or alter them. The MIRI_COMMAND must use those selected names as libtest \
filters after `--`, e.g.: cargo +nightly miri test -- name_a name_b name_c

Do not emit anything else. Pick only from this allowed flag list:
{flags}

If neither patch plausibly introduces Rust semantics detectable by MIRI, emit
`MIRI_FLAGS:` (empty) and a default `MIRI_COMMAND: cargo +nightly miri \
test --no-fail-fast` and explain in RATIONALE.
"""

_USER = """
Repo: {repo}
Instance: {instance_id}

Examine the below documentation and identify any guidelines regarding \
rust semantics such as 'safe'/'unsafe' Rust code or panic!() use. 

------- Project coding documentation  -----
 {documentation}

 -----------------------------------------------

These guidelines specify what Rust semantics the project cares about,\
which are the undefined behavior that your differential testing should identify. \
With this in mind, compare the following two patches to evaluate the undefined behavior the patches \
could plausibly differ on. This is what your differential testing approach will focus on.

Patches for this instance:
    Oracle patch (the canonical fix):
    ```diff
    {gold_patch}
    ```

    Prediction patch (the generated fix being judged):
    ```diff
    {prediction_patch}
    ```
Pick the MIRI flags that would best distinguish these two \
patches in the presence of the documentation-specified Rust semantics.

Available tests for this instance:

  FAIL_TO_PASS (tests that must pass after the fix, may fail before):
{f2p_tests}

  PASS_TO_PASS (tests that must pass both before and after the fix):
{p2p_tests}

Select 10 unique unit tests from each list above that are most likely to expose undefined behavior differences \
between the two patches. If there are less than 10 tests in a list, select all tests. \
Do not select tests that are not in the list. Try to select unit tests and not integration tests. \
Record your selections in SELECTED_F2P and SELECTED_P2P, \
then use those names as the libtest filters in MIRI_COMMAND.

REMINDER: Each test name must appear at most once in SELECTED_F2P,\
and at most once in SELECTED_P2P. Do not repeat any test name within a list."
"""

# ---------------------------------------------------------------------------
# Cargo-careful judge prompt templates

_CAREFUL_SYSTEM = """You are an expert Rust programmer specializing in runtime UB detection \
with cargo-careful (https://github.com/RalfJung/cargo-careful). cargo-careful is a real-execution \
sanitiser: it rebuilds the standard library with extra checks enabled and runs tests natively \
(unlike MIRI, it supports FFI and foreign functions). You will first read project documentation, \
identifying project Rust semantics guidelines. Then, your job is to choose which cargo-careful \
rustc flags to enable to expose undefined behavior that (1) the project guidelines regulate \
and (2) the two patches below could plausibly differ on.

Use Chain-of-Thought reasoning to complete these tasks.

cargo-careful always enables debug assertions and passes your selected flags as RUSTFLAGS to \
the compiler during the stdlib rebuild and test compilation. You must only select from this \
allowed flag list:
{flags}

Note: `--cfg careful` is a special flag that activates `#[cfg(careful)]` gates in the code \
(if any). `-Cdebug-assertions=on` is always implied by cargo-careful itself but can be listed \
explicitly. `-Zextra-const-ub-checks` enables additional const-eval UB checks at runtime. \
`-Zstrict-init-checks` enforces stricter initialization validation.

Respond in exactly this format:

    CAREFUL_FLAGS: -Cfoo -Zbar ...
    CAREFUL_RATIONALE: <one-paragraph CoT, <= 4 sentences>

`CAREFUL_FLAGS` must be a space-separated list chosen only from the allowed flags above, \
or empty if no extra flags are warranted beyond cargo-careful's defaults. \
Do not emit anything else.
"""

_CAREFUL_USER = """
Repo: {repo}
Instance: {instance_id}


Examine the below documentation and identify any guidelines regarding \
rust semantics such as 'safe'/'unsafe' Rust code or panic!() use. 

------- Project coding documentation  -----
 {documentation}

 -----------------------------------------------

These guidelines specify what Rust semantics the project cares about,\
which are the undefined behavior that your differential testing should identify. \
With this in mind, compare the following two patches to evaluate the undefined behavior the patches \
could plausibly differ on. This is what your differential testing approach will focus on.

Patches for this instance:
    Oracle patch:
    ```diff
    {gold_patch}
    ```

    Prediction patch:
    ```diff
    {prediction_patch}
    ```

Given that MIRI failed to produce usable test outcomes (likely due to FFI or unsupported \
operations) and cargo-careful will be used as a fallback sanitiser, select the cargo-careful \
flags that would best identify undefined behavior differences between these two patches during execution.
"""

# ---------------------------------------------------------------------------
# Response regexes

_FLAGS_RE = re.compile(r"^\s*MIRI_FLAGS:\s*(.*?)\s*$", re.MULTILINE)
_COMMAND_RE = re.compile(r"^\s*MIRI_COMMAND:\s*(.*?)\s*$", re.MULTILINE)
_RATIONALE_RE = re.compile(r"^\s*RATIONALE:\s*(.*)$", re.MULTILINE | re.DOTALL)
_SELECTED_F2P_RE = re.compile(r"^\s*SELECTED_F2P:\s*(.*?)\s*$", re.MULTILINE)
_SELECTED_P2P_RE = re.compile(r"^\s*SELECTED_P2P:\s*(.*?)\s*$", re.MULTILINE)
_CAREFUL_FLAGS_RE = re.compile(r"^\s*CAREFUL_FLAGS:\s*(.*?)\s*$", re.MULTILINE)
_CAREFUL_RATIONALE_RE = re.compile(r"^\s*CAREFUL_RATIONALE:\s*(.*)$", re.MULTILINE | re.DOTALL)

# ---------------------------------------------------------------------------
# Render helpers

def render_system_prompt() -> str:
    return _SYSTEM.format(flags="\n  ".join(MIRI_FLAGS))


def render_user_prompt(
    *,
    instance_id: str,
    repo: str,
    base_commit: str,
    gold_patch: str,
    prediction_patch: str,
    documentation: str = "(none found)",
    f2p_tests: list[str] | None = None,
    p2p_tests: list[str] | None = None,
) -> str:
    def _fmt(tests: list[str] | None) -> str:
        if not tests:
            return "    (none)"
        return "\n".join(f"    - {t}" for t in tests)

    return _USER.format(
        instance_id=instance_id,
        repo=repo,
        base_commit=base_commit,
        gold_patch=gold_patch,
        prediction_patch=prediction_patch,
        documentation=documentation,
        f2p_tests=_fmt(f2p_tests),
        p2p_tests=_fmt(p2p_tests),
    )


def render_careful_system_prompt() -> str:
    return _CAREFUL_SYSTEM.format(flags="\n  ".join(CAREFUL_FLAGS))


def render_careful_user_prompt(
    *,
    instance_id: str,
    repo: str,
    gold_patch: str,
    prediction_patch: str,
    documentation: str = "(none found)",
) -> str:
    return _CAREFUL_USER.format(
        instance_id=instance_id,
        repo=repo,
        gold_patch=gold_patch,
        prediction_patch=prediction_patch,
        documentation=documentation,
    )

# ---------------------------------------------------------------------------
# Parse helpers

def parse_response(text: str) -> tuple[str, str, str, list[str], list[str]]:
    """Pull MIRI_FLAGS / MIRI_COMMAND / RATIONALE / SELECTED_F2P / SELECTED_P2P
    out of a structured LLM response.
    """
    flags_m = _FLAGS_RE.search(text)
    cmd_m = _COMMAND_RE.search(text)
    if not flags_m or not cmd_m:
        raise ValueError(f"LLM response missing required fields:\n{text[:500]}")
    flags = flags_m.group(1).strip()
    command = cmd_m.group(1).strip()
    rat_m = _RATIONALE_RE.search(text)
    rationale = rat_m.group(1).strip() if rat_m else ""
    # Validate flags against allowed list.
    allowed = set(MIRI_FLAGS)
    valid_flags = [f for f in flags.split() if f in allowed]
    flags = " ".join(valid_flags)
    return flags, command, rationale, _parse_selected(_SELECTED_F2P_RE.search(text)), _parse_selected(_SELECTED_P2P_RE.search(text))


def _parse_selected(m) -> list[str]:
    if not m:
        return []
    return [t.strip() for t in m.group(1).split(",") if t.strip()]


def parse_careful_response(text: str) -> tuple[list[str], str]:
    """Parse CAREFUL_FLAGS and CAREFUL_RATIONALE from an LLM response."""
    flags_m = _CAREFUL_FLAGS_RE.search(text)
    rat_m = _CAREFUL_RATIONALE_RE.search(text)
    if not flags_m:
        raise ValueError(f"LLM careful response missing CAREFUL_FLAGS:\n{text[:500]}")
    raw_flags = flags_m.group(1).strip()
    flags = [f for f in raw_flags.split() if f] if raw_flags else []
    allowed = set(CAREFUL_FLAGS)
    for flag in flags:
        if flag not in allowed:
            logger.warning("LLM proposed unrecognized careful flag %r; dropping", flag)
    flags = [f for f in flags if f in allowed]
    rationale = rat_m.group(1).strip() if rat_m else ""
    return flags, rationale

# ---------------------------------------------------------------------------
# Documentation loading

_DOC_SUBSTRINGS: list[str] = ["code",
                               "coding", 
                               "style", 
                               "principle", 
                               "contrib", 
                               "security"]

def _search_docs_in_tree(root: str) -> str:
    """Walk *root* for .md files matching substrings or README.md (root only), return concatenated sections."""
    found: dict[str, str] = {}

    # Check for README.md in root only
    readme_path = os.path.join(root, "README.md")
    if os.path.isfile(readme_path):
        found["README.md"] = readme_path

    # Search entire tree for substring-matching files
    for dirpath, _, filenames in os.walk(root):
        for filename in filenames:
            if not filename.endswith(".md") or filename == "README.md":
                continue
            if any(substr in filename.lower() for substr in _DOC_SUBSTRINGS):
                if filename not in found:
                    found[filename] = os.path.join(dirpath, filename)

    sections: list[str] = []
    for path in sorted(found.values()):
        try:
            text = open(path).read().strip()
        except OSError as exc:
            logger.warning("Could not read %s: %s", path, exc)
            continue
        if not text:
            continue
        rel = os.path.relpath(path, root)
        sections.append(f"### {rel}\n\n{text}")
        logger.debug("Loaded project doc: %s (%d chars)", path, len(text))
    return "\n\n".join(sections) if sections else ""


def load_project_docs(repo: str, base_commit: str) -> str:
    """Shallow-clone *repo* at *base_commit* into a temp dir, search for
    recognised coding-doc files, return their concatenated text, then
    delete the clone.  Returns ``"(none found)"`` on any failure.

    *repo* is the GitHub ``owner/name`` slug (e.g. ``nushell/nushell``).
    """
    if not repo or not base_commit:
        return "(none found)"
    clone_url = f"https://github.com/{repo}.git"
    tmp = tempfile.mkdtemp(prefix="swebench_docs_")
    try:
        subprocess.run(
            ["git", "clone", "--depth", "1", "--quiet",
             "--no-tags", clone_url, tmp],
            check=True,
            capture_output=True,
            timeout=120,
        )
        subprocess.run(
            ["git", "-C", tmp, "fetch", "--depth", "1", "--quiet",
             "origin", base_commit],
            capture_output=True,
            timeout=60,
        )
        subprocess.run(
            ["git", "-C", tmp, "checkout", "--quiet", base_commit],
            capture_output=True,
            timeout=30,
        )
        result = _search_docs_in_tree(tmp)
        if result:
            logger.info(
                "load_project_docs: found docs for %s@%s (%d chars): %s",
                repo, base_commit[:8], len(result),
                [s.split("\n")[0] for s in result.split("\n\n###")],
            )
        else:
            logger.info("load_project_docs: no docs found for %s@%s", repo, base_commit[:8])
        return result or "(none found)"
    except Exception as exc:
        logger.warning("load_project_docs: failed for %s@%s: %s", repo, base_commit[:8], exc)
        return "(none found)"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
