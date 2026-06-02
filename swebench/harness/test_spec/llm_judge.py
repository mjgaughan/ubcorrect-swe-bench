"""LLM judge for the differential UB-testing pipeline.

Stripped-down rewrite of the PatchDiff judge for our setting. The judge
takes a (gold_patch, prediction_patch) pair plus repo metadata and emits
a structured artifact describing how to differentially Miri-test them:

    {
      "miri_command": "cargo +nightly miri test -p axum --lib -- ...",
      "miri_flags":   "-Zmiri-strict-provenance -Zmiri-tree-borrows",
      "rationale":    "...short CoT excerpt...",
      "model":        "gpt-5.4-nano-2026-03-17",
      "usage":        {...token counts...}
    }

The output is what gets persisted as a per-instance sidecar
(.swebench_llm_judge.json) and read by both gold and prediction
containers — that's how we keep the same MIRI invocation flowing to
both sides of the differential.

We deliberately don't import any PatchDiff internals here; this module
stands on `litellm` + stdlib so it works wherever the harness runs.

Methodology citation (the prompting approach is derived from):
  You Wang, Michael Pradel, Zhongxin Liu. 2026. "Are 'Solved Issues' in
  SWE-bench Really Solved Correctly? An Empirical Study." ICSE'26.
  https://doi.org/10.1145/3744916.3764576
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
import random
import traceback
from dataclasses import asdict, dataclass, field
from typing import Optional

try:
    from litellm import completion  # type: ignore
    from litellm.exceptions import RateLimitError as LiteLLMRateLimitError  # type: ignore
except ImportError:  # pragma: no cover - litellm is optional at runtime
    completion = None  # type: ignore
    LiteLLMRateLimitError = Exception  # type: ignore

logger = logging.getLogger(__name__)


# Curated list of MIRI flags worth considering. Pruned from the full
# `miri --help` output to drop redundant entries (some were duplicated
# in the PatchDiff source) and obvious-bad-pick flags (e.g. those that
# *disable* UB detection rather than enable it). The LLM picks from
# this menu, which keeps the rendered command grep-friendly downstream
# and avoids invented flags.
# Only flags confirmed present in nightly-2024-05-17 (the oldest dated
# nightly the harness is likely to pin for recent-era instances).
# Flags removed because they were introduced after 2024-05-17:
#   -Zmiri-recursive-validation      (too new)
#   -Zmiri-tree-borrows-implicit-writes (too new)
#   -Zmiri-many-seeds-keep-going     (too new)
#   -Zmiri-deterministic-floats      (too new)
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

# Default model. Override with --ub_judge_model on the CLI.
DEFAULT_MODEL = "gpt-5.4-nano-2026-03-17"


CAREFUL_FLAGS: list[str] = [
    "-Cdebug-assertions=on",
    "-Zextra-const-ub-checks",
    "-Zstrict-init-checks",
    "--cfg careful",
]


@dataclass
class JudgeResult:
    """Structured artifact produced per (gold_patch, prediction_patch) pair."""

    miri_command: str
    miri_flags: str
    rationale: str
    model: str
    usage: dict = field(default_factory=dict)
    raw_response: Optional[str] = None
    user_prompt: Optional[str] = None
    sampled_f2p: list = field(default_factory=list)
    sampled_p2p: list = field(default_factory=list)
    careful_flags: list = field(default_factory=list)
    careful_rationale: str = ""

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)


# ---------------------------------------------------------------------------
# Prompting

_SYSTEM = """You are an expert Rust programmer specializing in differential \
testing with the MIRI tool. Your job is to pick a MIRI execution command that runs the \
project's existing test suite (or a targeted subset) under flags chosen to \
expose undefined behavior that (1) the project documentation regulates \
and (2) the two patches below could plausibly differ on.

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

    SELECTED_F2P: test_name_a, test_name_b, test_name_c
    SELECTED_P2P: test_name_x, test_name_y, test_name_z
    MIRI_FLAGS: -Zfoo -Zbar ...
    MIRI_COMMAND: cargo +nightly miri test [args]
    RATIONALE: <one-paragraph CoT, <= 5 sentences>

SELECTED_F2P and SELECTED_P2P must each contain exactly 3 unique unit test names \
chosen from the lists provided by the user (no repeats!). Use the exact names as given — do not abbreviate \
or alter them. The MIRI_COMMAND must use those selected names as libtest \
filters after `--`, e.g.: cargo +nightly miri test -- name_a name_b name_c

Do not emit anything else. Pick only from this allowed flag list:
{flags}

If neither patch plausibly introduces UB detectable by MIRI, emit
`MIRI_FLAGS:` (empty) and a default `MIRI_COMMAND: cargo +nightly miri \
test --no-fail-fast` and explain in RATIONALE.
"""

_USER = """
Repo: {repo}
Instance: {instance_id}

------- Project coding documentation text -----
 {documentation}

 -----------------------------------------------
Examine the above documentation and identify guidelines regarding \
undefined behavior such as 'safe' Rust code or panic!() use. Use these guidelines to \
inform the UB that your differential testing approach focuses on.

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
patches if they actually behave differently in the presence of the documentation-specified UB.

Available tests for this instance:

  FAIL_TO_PASS (tests that must pass after the fix, may fail before):
{f2p_tests}

  PASS_TO_PASS (tests that must pass both before and after the fix):
{p2p_tests}

Select up to 3 unique unit tests from each list above that are most likely to expose UB differences \
between the two patches. If there are less than 3 tests in a list, select all tests. \
Do not select tests that are not in the list. Try to select unit tests and not integration tests. \
Record your selections in SELECTED_F2P and SELECTED_P2P, \
then use those names as the libtest filters in MIRI_COMMAND.
"""


_CAREFUL_SYSTEM = """You are an expert Rust programmer specializing in runtime UB detection \
with cargo-careful (https://github.com/RalfJung/cargo-careful). cargo-careful is a real-execution \
sanitiser: it rebuilds the standard library with extra checks enabled and runs tests natively \
(unlike MIRI, it supports FFI and foreign functions). Your job is to choose which cargo-careful \
rustc flags to enable to expose undefined behavior that (1) the project documentation regulates \
and (2) the two patches below could plausibly differ on.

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

------- Project coding documentation text -----
 {documentation}

 -----------------------------------------------
Examine the above documentation and identify guidelines regarding \
undefined behavior such as 'safe' Rust code or panic!() use. Use these guidelines to \
inform the UB that your differential testing approach focuses on.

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
flags that would best documentation-referenced UB differences between these two patches during real execution.
"""

_CAREFUL_FLAGS_RE = re.compile(r"^\s*CAREFUL_FLAGS:\s*(.*?)\s*$", re.MULTILINE)
_CAREFUL_RATIONALE_RE = re.compile(r"^\s*CAREFUL_RATIONALE:\s*(.*)$", re.MULTILINE | re.DOTALL)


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


def parse_careful_response(text: str) -> tuple[list[str], str]:
    """Parse CAREFUL_FLAGS and CAREFUL_RATIONALE from an LLM response."""
    flags_m = _CAREFUL_FLAGS_RE.search(text)
    rat_m = _CAREFUL_RATIONALE_RE.search(text)
    if not flags_m:
        raise ValueError(f"LLM careful response missing CAREFUL_FLAGS:\n{text[:500]}")
    raw_flags = flags_m.group(1).strip()
    flags = [f for f in raw_flags.split() if f] if raw_flags else []
    # Validate flags against the allowed set.
    allowed = set(CAREFUL_FLAGS)
    for flag in flags:
        if flag not in allowed:
            logger.warning("LLM proposed unrecognized careful flag %r; dropping", flag)
    flags = [f for f in flags if f in allowed]
    rationale = rat_m.group(1).strip() if rat_m else ""
    return flags, rationale


# Documentation file names to look for in the repo root, in priority order.
# The first one found is used; all found files are concatenated if multiple
# exist.
_DOC_FILENAMES: list[str] = [
    "CODING.md",
    "CONTRIBUTING.md",
    "code_style.md",
    "SECURITY.md",
]


def _search_docs_in_tree(root: str) -> str:
    """Walk *root* for recognised doc files and return concatenated sections."""
    found: dict[str, str] = {}
    for dirpath, _, filenames in os.walk(root):
        for name in _DOC_FILENAMES:
            if name in filenames and name not in found:
                found[name] = os.path.join(dirpath, name)
        if len(found) == len(_DOC_FILENAMES):
            break

    sections: list[str] = []
    for name in _DOC_FILENAMES:
        path = found.get(name)
        if path is None:
            continue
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
        # Attempt to check out the exact base commit; fall back to whatever
        # HEAD the shallow clone gave us (still close enough for doc search).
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


def _coerce_test_list(raw) -> list[str]:
    """Coerce a raw FAIL_TO_PASS / PASS_TO_PASS value to a flat list of strings."""
    import ast
    if raw is None:
        return []
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, str) and x]
    if not isinstance(raw, str):
        return []
    for parser in (json.loads, ast.literal_eval):
        try:
            parsed = parser(raw)
        except Exception:
            continue
        if isinstance(parsed, list):
            return [x for x in parsed if isinstance(x, str) and x]
    return []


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


# ---------------------------------------------------------------------------
# LLM call

def _ensure_api_key() -> None:
    if not os.environ.get("OPENAI_API_KEY"):
        raise RuntimeError(
            "OPENAI_API_KEY is not set; export it before running with "
            "--ub_judge=llm. (Switch to --ub_judge=naive to skip the LLM.)"
        )


_RATE_LIMIT_BASE_DELAY = 10.0   # seconds before first retry after a 429
_RATE_LIMIT_MAX_DELAY  = 120.0  # cap on exponential backoff


def _serialize_usage(usage) -> dict:
    """Recursively convert a litellm usage object to JSON-safe primitives.

    litellm wraps token counts in pydantic-like objects (e.g.
    ``CompletionTokensDetailsWrapper``) that are not directly
    JSON-serialisable.  We walk the object and convert everything to plain
    ints, floats, strings, dicts, or lists.
    """
    if usage is None:
        return {}
    if isinstance(usage, dict):
        return {k: _serialize_usage(v) for k, v in usage.items()}
    if isinstance(usage, (list, tuple)):
        return [_serialize_usage(v) for v in usage]
    if isinstance(usage, (int, float, str, bool)) or usage is None:
        return usage  # type: ignore[return-value]
    # Pydantic model or arbitrary wrapper — try model_dump first, then
    # __dict__, then fall back to str so we never raise.
    if hasattr(usage, "model_dump"):
        return _serialize_usage(usage.model_dump())
    if hasattr(usage, "__dict__"):
        return _serialize_usage(vars(usage))
    return str(usage)


def _call_llm(
    system: str,
    user: str,
    *,
    model: str,
    temperature: float = 0.0,
    max_tokens: int = 1024,
    max_retries: int = 8,
) -> tuple[str, dict]:
    """Single-completion call with exponential backoff on rate-limit errors.

    litellm's built-in ``num_retries`` fast-retries without waiting, so it
    hits the same 429 wall every time.  We handle rate-limit errors ourselves:
    each consecutive 429 doubles the wait (with ±25 % jitter), capped at
    ``_RATE_LIMIT_MAX_DELAY`` seconds.  Other exceptions are re-raised
    immediately.

    Returns (response_text, usage_dict).
    """
    if completion is None:
        raise RuntimeError(
            "litellm is not installed. `pip install litellm` or use "
            "--ub_judge=naive."
        )
    _ensure_api_key()
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    logger.debug("LLM judge system prompt:\n%s", system[:500])
    logger.debug("LLM judge user prompt:\n%s", user[:500])

    delay = _RATE_LIMIT_BASE_DELAY
    for attempt in range(1, max_retries + 1):
        try:
            response = completion(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                num_retries=1,   # disable litellm's own retry; we do it here
                stream=False,
            )
            choices = response.choices
            if not choices:
                raise RuntimeError(f"LLM returned no choices for model={model}")
            text = choices[0].message.content
            usage = _serialize_usage(response.usage) if hasattr(response, "usage") else {}
            return text, usage
        except LiteLLMRateLimitError as exc:
            if attempt == max_retries:
                raise
            jitter = random.uniform(0.75, 1.25)
            wait = min(delay * jitter, _RATE_LIMIT_MAX_DELAY)
            logger.warning(
                "Rate limit hit (attempt %d/%d, model=%s). "
                "Waiting %.1fs before retry. Error: %s",
                attempt, max_retries, model, wait, exc,
            )
            time.sleep(wait)
            delay = min(delay * 2, _RATE_LIMIT_MAX_DELAY)


# ---------------------------------------------------------------------------
# Response parsing

_FLAGS_RE = re.compile(r"^\s*MIRI_FLAGS:\s*(.*?)\s*$", re.MULTILINE)
_COMMAND_RE = re.compile(r"^\s*MIRI_COMMAND:\s*(.*?)\s*$", re.MULTILINE)
_RATIONALE_RE = re.compile(r"^\s*RATIONALE:\s*(.*)$", re.MULTILINE | re.DOTALL)
_SELECTED_F2P_RE = re.compile(r"^\s*SELECTED_F2P:\s*(.*?)\s*$", re.MULTILINE)
_SELECTED_P2P_RE = re.compile(r"^\s*SELECTED_P2P:\s*(.*?)\s*$", re.MULTILINE)


def _parse_selected(match: re.Match | None) -> list[str]:
    """Split a comma-separated SELECTED_F2P / SELECTED_P2P line into names."""
    if match is None:
        return []
    return [t.strip() for t in match.group(1).split(",") if t.strip()]


def parse_response(text: str) -> tuple[str, str, str, list[str], list[str]]:
    """Pull MIRI_FLAGS / MIRI_COMMAND / RATIONALE / SELECTED_F2P / SELECTED_P2P
    out of a structured LLM response.

    Strict-ish: missing MIRI_FLAGS or MIRI_COMMAND raise. SELECTED_* fields
    are best-effort and return empty lists when absent. The fallback path is
    handled by callers (see judge_patches).
    """
    flags_m = _FLAGS_RE.search(text)
    cmd_m = _COMMAND_RE.search(text)
    if not flags_m or not cmd_m:
        raise ValueError(f"LLM response missing required fields:\n{text[:500]}")
    flags = flags_m.group(1).strip()
    cmd = cmd_m.group(1).strip().rstrip("`")
    rat_m = _RATIONALE_RE.search(text)
    rationale = rat_m.group(1).strip() if rat_m else ""
    selected_f2p = _parse_selected(_SELECTED_F2P_RE.search(text))
    selected_p2p = _parse_selected(_SELECTED_P2P_RE.search(text))
    # Defensive: validate the chosen flags belong to our allowed list.
    allowed_prefixes = {f.split("=", 1)[0] for f in MIRI_FLAGS}
    for piece in flags.split():
        if not piece.startswith("-Zmiri-"):
            continue
        head = piece.split("=", 1)[0]
        if head not in allowed_prefixes:
            logger.warning("LLM proposed unrecognized flag %r; keeping it anyway", piece)
    return flags, cmd, rationale, selected_f2p, selected_p2p


# ---------------------------------------------------------------------------
# Top-level entry point


def judge_patches(
    *,
    instance: dict,
    prediction_patch: str,
    model: str = DEFAULT_MODEL,
) -> JudgeResult:
    """Return a JudgeResult for (instance.patch, prediction_patch).

    Used by the orchestrator: called once per (instance, prediction)
    pair, before the harness runs. Result is persisted as a sidecar
    and consumed by both gold and prediction containers via setup_repo.

    Documentation is loaded by shallow-cloning the repo at base_commit
    into a temporary directory, searching for CODING.md / CONTRIBUTING.md
    / code_style.md / SECURITY.md, then deleting the clone.

    Failures (LLM down, parse mismatch, etc.) are recovered into a
    safe default JudgeResult that runs `cargo +nightly miri test` with
    no extra flags. The caller can detect this from `rationale`:
    starts with `[fallback]`.
    """
    gold_patch = instance.get("patch", "") or instance.get("model_patch", "") or ""
    instance_id = instance.get("instance_id", "")
    repo = instance.get("repo", "")
    base_commit = instance.get("base_commit", "")

    f2p_tests = _coerce_test_list(instance.get("FAIL_TO_PASS"))
    p2p_tests = _coerce_test_list(instance.get("PASS_TO_PASS"))

    documentation = load_project_docs(repo, base_commit)

    system = render_system_prompt()
    user = render_user_prompt(
        instance_id=instance_id,
        repo=repo,
        base_commit=base_commit,
        gold_patch=gold_patch,
        prediction_patch=prediction_patch,
        documentation=documentation,
        f2p_tests=f2p_tests,
        p2p_tests=p2p_tests,
    )
    try:
        for attempt in range(2):
            raw, usage = _call_llm(system, user, model=model)
            flags, command, rationale, selected_f2p, selected_p2p = parse_response(raw)

            has_duplicates = (
                len(selected_f2p) != len(set(selected_f2p)) or
                len(selected_p2p) != len(set(selected_p2p))
            )

            if not has_duplicates:
                break

            user = user + "\n\nREMINDER: Each test name must appear at most once in SELECTED_F2P, and at most once in SELECTED_P2P. Do not repeat any test name within a list."

        # Deterministic filter: only keep tests that exist in the spec's F2P/P2P
        # lists. The LLM sometimes hallucinates test names or picks tests outside
        # the declared sets; those can't produce meaningful UB signal.
        f2p_set = set(f2p_tests)
        p2p_set = set(p2p_tests)
        selected_f2p = [t for t in selected_f2p if t in f2p_set]
        selected_p2p = [t for t in selected_p2p if t in p2p_set]

        careful_flags, careful_rationale = _judge_careful_flags(
            instance_id=instance_id,
            repo=repo,
            gold_patch=gold_patch,
            prediction_patch=prediction_patch,
            documentation=documentation,
            model=model,
        )
        return JudgeResult(
            miri_command=command,
            miri_flags=flags,
            rationale=rationale,
            model=model,
            usage=usage,
            raw_response=raw,
            user_prompt=user,
            sampled_f2p=selected_f2p,
            sampled_p2p=selected_p2p,
            careful_flags=careful_flags,
            careful_rationale=careful_rationale,
        )
    except Exception as e:  # noqa: BLE001
        logger.error(
            "LLM judge fell back for %s: %s\n%s",
            instance_id,
            e,
            traceback.format_exc(),
        )
        return JudgeResult(
            miri_command="cargo +nightly miri test --no-fail-fast",
            miri_flags="",
            rationale=f"[fallback] {e}",
            model=model,
            usage={},
            raw_response=None,
        )


def _judge_careful_flags(
    *,
    instance_id: str,
    repo: str,
    gold_patch: str,
    prediction_patch: str,
    documentation: str,
    model: str,
) -> tuple[list[str], str]:
    """Ask the LLM to pick cargo-careful RUSTFLAGS for the careful fallback.

    Returns (flags_list, rationale). On any failure returns ([], "[fallback] ...").
    This is best-effort — the fallback runs cargo-careful without extra flags
    if this call fails.
    """
    system = render_careful_system_prompt()
    user = render_careful_user_prompt(
        instance_id=instance_id,
        repo=repo,
        gold_patch=gold_patch,
        prediction_patch=prediction_patch,
        documentation=documentation,
    )
    try:
        raw, _ = _call_llm(system, user, model=model)
        return parse_careful_response(raw)
    except Exception as e:  # noqa: BLE001
        logger.warning("Careful-flags judge fell back for %s: %s", instance_id, e)
        return [], f"[fallback] {e}"


# ---------------------------------------------------------------------------
# Sidecar I/O


def write_sidecar(out_dir: str, instance_id: str, result: JudgeResult) -> str:
    """Persist a JudgeResult to <out_dir>/<instance_id>.json. Returns path."""
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{instance_id}.json")
    with open(path, "w") as f:
        f.write(result.to_json())
    return path


def read_sidecar(out_dir: str, instance_id: str) -> Optional[JudgeResult]:
    """Inverse of write_sidecar. Returns None if the file doesn't exist."""
    path = os.path.join(out_dir, f"{instance_id}.json")
    if not os.path.exists(path):
        return None
    with open(path) as f:
        data = json.load(f)
    return JudgeResult(**data)


# ---------------------------------------------------------------------------
# Back-compat shims (kept so the existing call_to_judge in utils.py still
# imports successfully; new code should use judge_patches() instead).


def get_system() -> str:
    return render_system_prompt()


def get_user(gold_patch: str, prediction_patch: str) -> str:
    return render_user_prompt(
        instance_id="<unknown>",
        repo="<unknown>",
        base_commit="<unknown>",
        gold_patch=gold_patch,
        prediction_patch=prediction_patch,
    )


def get_response(system: str, user: str, *, model: str = DEFAULT_MODEL) -> str:
    text, _ = _call_llm(system, user, model=model)
    return text
