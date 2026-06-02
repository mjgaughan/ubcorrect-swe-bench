"""LLM judge for the differential UB-testing pipeline.

Stripped-down rewrite of the PatchDiff judge for our setting. The judge
takes a (gold_patch, prediction_patch) pair plus repo metadata and emits
a structured artifact describing how to differentially Miri-test them:

The output is what gets persisted as a per-instance sidecar
(.swebench_llm_judge.json) and read by both gold and prediction
containers — that's how we keep the same MIRI invocation flowing to
both sides of the differential.

Methodology citation (the prompting approach is derived from):
  You Wang, Michael Pradel, Zhongxin Liu. 2026. "Are 'Solved Issues' in
  SWE-bench Really Solved Correctly? An Empirical Study." ICSE'26.
  https://doi.org/10.1145/3744916.3764576
"""
from __future__ import annotations

import json
import logging
import os
import time
import random
import traceback
from dataclasses import asdict, dataclass, field
from typing import Optional

try:
    from litellm import completion
    from litellm.exceptions import RateLimitError as LiteLLMRateLimitError
except ImportError:
    completion = None
    LiteLLMRateLimitError = Exception

from .llm_prompts import (
    load_project_docs,
    parse_careful_response,
    parse_response,
    render_careful_system_prompt,
    render_careful_user_prompt,
    render_system_prompt,
    render_user_prompt,
)

logger = logging.getLogger(__name__)

# Default model. Override with --ub_judge_model on the CLI.
DEFAULT_MODEL = "gpt-5.4-nano-2026-03-17"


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
