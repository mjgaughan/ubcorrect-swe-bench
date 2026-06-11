# Why Multi-SWE-bench was not integrated into our evaluation harness

This note backs the Overleaf L302 statement on why we did not build a
Multi-SWE-bench evaluation path in our forked harness. Everything below
is grounded in the Multi-SWE-bench Rust slice we pulled for the pilot
(`data/0_benchmark-sets/20260218_multi-swe-bench_nushell.jsonl`, 14
nushell PRs) and the upstream Multi-SWE-bench harness.

## The blocker, in one line

Multi-SWE-bench instances are not in the SWE-bench schema our harness
consumes, and Multi-SWE-bench externalizes per-repository build/test
recipes as harness *code* (built into Docker images per instance)
rather than as portable per-instance data — so adopting it would mean
either translating every instance or re-hosting their harness, neither
of which the pilot's Rust slice justified.

## The concrete mismatches

Our harness (a SWE-bench fork) ingests the SWE-bench instance schema and
resolves each instance's build/test commands from a per-`(repo,
version)` spec table (`swebench/harness/constants/rust.py`). A
Multi-SWE-bench instance does not fit that contract:

1. **Different field names and shape.** Multi-SWE-bench rows carry
   `org`, `repo`, `number`, `base`, and `fix_patch`; the SWE-bench
   schema our harness reads expects `instance_id`, an org-qualified
   `repo` (`nushell/nushell`), `base_commit`, `patch`, and `version`.
   In the Multi-SWE-bench rows `repo` is unqualified (`nushell`, with
   `org` in a separate field) and there is no `version` field — and
   `version` is exactly what our spec lookup keys on to pick the
   toolchain and test command.

2. **Test outcomes are nested status dicts, not flat name lists.**
   Our grader consumes `FAIL_TO_PASS` / `PASS_TO_PASS` as flat lists of
   test names. Multi-SWE-bench stores `f2p_tests` / `p2p_tests` (plus
   `s2p_tests`, `n2p_tests`) as nested dicts of the form
   `{test_name: {"run": ..., "test": ..., "fix": ...}}`, encoding the
   per-phase outcome rather than a name list. There is no direct
   field our existing report logic can read.

3. **The build/test recipe lives in the benchmark's harness code, not
   on the instance.** Multi-SWE-bench evaluation builds a Docker image
   per instance and runs the benchmark's own per-repository
   configuration (base image, dependency install, build command, test
   command, and a language-specific log parser) to produce its
   correctness signal. Reproducing a Multi-SWE-bench Rust instance in
   our harness therefore means re-deriving and hand-maintaining that
   recipe per instance — the same per-`(repo, version)` spec-authoring
   burden that already dominates our rust-swe-bench and
   swe-bench-plus-plus integration, but starting from scratch for a
   benchmark whose recipes we'd have to reverse-engineer.

## Why we didn't pay that cost for the pilot

The Multi-SWE-bench Rust slice we needed is 14 nushell PRs. Those
overlap in repository with nushell coverage we already support through
the `swe-bench-multilingual` and rscore nushell spec paths, so the
marginal benchmark diversity from porting Multi-SWE-bench's harness did
not justify the per-instance spec-authoring (or the alternative of
standing up and maintaining Multi-SWE-bench's own Docker harness
alongside ours). We accordingly scoped the pilot to the benchmarks our
harness already ingests (rscore-swe-bench, swe-bench-multilingual,
swe-bench-plus-plus, rust-swe-bench).

---

## Drop-in prose for Overleaf L302

> We did not integrate Multi-SWE-bench into our evaluation harness.
> Multi-SWE-bench instances do not conform to the SWE-bench schema our
> (forked) harness ingests — they use a distinct field layout
> (`org`/`repo`/`number`/`base`/`fix_patch` with no `version`) and
> encode per-test outcomes as nested status dictionaries rather than the
> flat fail-to-pass / pass-to-pass name lists our grader consumes — and,
> more fundamentally, Multi-SWE-bench externalizes each repository's
> build and test recipe as harness code that builds a Docker image per
> instance, rather than as portable per-instance data. Adopting it would
> have required either translating every instance into our schema or
> re-hosting Multi-SWE-bench's own harness, and since the Rust slice we
> required (14 nushell pull requests) overlaps with nushell coverage
> already provided through our swe-bench-multilingual path, the
> integration cost was not warranted for this study.
