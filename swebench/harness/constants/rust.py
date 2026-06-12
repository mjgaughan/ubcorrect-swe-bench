from pathlib import Path

from swebench.harness.constants import rustsb_constants


def _write_cargo_lock_script(filename: str) -> list[str]:
    """Generate pre_install commands to write Cargo.lock from fixtures."""
    fixtures_dir = Path(__file__).parent / "fixtures"
    cargo_lock_content = (fixtures_dir / filename).read_text()
    return [
        f"cat > Cargo.lock <<'EOF_CARGO_LOCK'\n{cargo_lock_content}\nEOF_CARGO_LOCK"
    ]


_TEST_CARGO = "cargo test --no-fail-fast --all-features"


def _coerce_rustsb_list(value: list | str | None) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str) and item]
    if isinstance(value, str):
        return [value] if value else []
    return []


def _adapt_rustsb_spec(raw_spec: dict) -> dict:
    adapted: dict[str, object] = {}
    rustc = raw_spec.get("rustc")
    if rustc:
        adapted["docker_specs"] = {"rust_version": rustc}

    pre_install: list[str] = []
    env_exports: list[str] = []
    for cmd in _coerce_rustsb_list(raw_spec.get("env_setup")):
        if cmd.lstrip().startswith("export "):
            env_exports.append(cmd.strip())
        else:
            pre_install.append(cmd)
    pre_install.extend(_coerce_rustsb_list(raw_spec.get("pre_install")))
    if pre_install:
        adapted["pre_install"] = pre_install

    for key in ("install", "build"):
        if key in raw_spec:
            items = _coerce_rustsb_list(raw_spec.get(key))
            if items:
                adapted[key] = items

    test_cmd = raw_spec.get("test_cmd")
    if test_cmd is None:
        test_cmd = _TEST_CARGO
    if env_exports:
        exports = " && ".join(env_exports)
        if isinstance(test_cmd, list):
            test_cmd = [f"{exports} && {cmd}" for cmd in test_cmd]
        elif isinstance(test_cmd, str):
            test_cmd = f"{exports} && {test_cmd}"
    adapted["test_cmd"] = (
        test_cmd
        if isinstance(test_cmd, list)
        else [test_cmd]
    )
    return adapted


def _adapt_rustsb_specs(raw_specs: dict[str, dict]) -> dict[str, dict]:
    return {version: _adapt_rustsb_spec(spec) for version, spec in raw_specs.items()}

# ===========================================================================
# Original rscore-swe-bench specs (instance-id keyed)
# ===========================================================================

SPECS_RIPGREP = {
    "2576": {
        "docker_specs": {"rust_version": "1.81"},
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --package ripgrep --test integration --no-run"
        ],
        "test_cmd": [
            "RUSTFLAGS=-Awarnings cargo test --package ripgrep --test integration -- regression"
        ],
    },
    "2209": {
        "docker_specs": {"rust_version": "1.81"},
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --package ripgrep --test integration --no-run"
        ],
        "test_cmd": [
            "RUSTFLAGS=-Awarnings cargo test --package ripgrep --test integration -- regression::r2208 --exact"
        ],
    },
}

SPECS_BAT = {
    "3108": {
        "docker_specs": {"rust_version": "1.81"},
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --package bat --test integration_tests pag --no-run"
        ],
        "test_cmd": [
            "RUSTFLAGS=-Awarnings cargo test --package bat --test integration_tests pag"
        ],
    },
    "2835": {
        "docker_specs": {"rust_version": "1.81"},
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --package bat --test integration_tests header --no-run"
        ],
        "test_cmd": [
            "RUSTFLAGS=-Awarnings cargo test --package bat --test integration_tests header"
        ],
    },
    "2650": {
        "docker_specs": {"rust_version": "1.81"},
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --package bat --test integration_tests map_syntax --no-run"
        ],
        "test_cmd": [
            "RUSTFLAGS=-Awarnings cargo test --package bat --test integration_tests map_syntax"
        ],
    },
    "2393": {
        "docker_specs": {"rust_version": "1.81"},
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --package bat --test integration_tests cache_ --no-run"
        ],
        "test_cmd": [
            "RUSTFLAGS=-Awarnings cargo test --package bat --test integration_tests cache_"
        ],
    },
    "2201": {
        "docker_specs": {"rust_version": "1.81"},
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --package bat --test integration_tests pag --no-run"
        ],
        "test_cmd": [
            "RUSTFLAGS=-Awarnings cargo test --package bat --test integration_tests pag"
        ],
    },
    "2260": {
        "docker_specs": {"rust_version": "1.81"},
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --package bat --test integration_tests syntax --no-run"
        ],
        "test_cmd": [
            "RUSTFLAGS=-Awarnings cargo test --package bat --test integration_tests syntax"
        ],
    },
    "1892": {
        "docker_specs": {"rust_version": "1.81"},
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --package bat --test integration_tests ignored_suffix_arg --no-run"
        ],
        "test_cmd": [
            "RUSTFLAGS=-Awarnings cargo test --package bat --test integration_tests ignored_suffix_arg"
        ],
    },
    "562": {
        "docker_specs": {"rust_version": "1.81"},
        # Any fetch or build command makes the gold patch fail for some reason
        "test_cmd": [
            "RUSTFLAGS=-Awarnings cargo test --package bat --test integration_tests cache"
        ],
    },
}

SPECS_RUFF = {
    "15626": {
        "docker_specs": {"rust_version": "1.84"},
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --package ruff_linter --lib rules::flake8_simplify::tests --no-run"
        ],
        "test_cmd": [
            "cargo test --package ruff_linter --lib rules::flake8_simplify::tests",
        ],
    },
    "15543": {
        "docker_specs": {"rust_version": "1.84"},
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --package ruff_linter --lib rules::pyupgrade --no-run"
        ],
        "test_cmd": [
            "cargo test --package ruff_linter --lib rules::pyupgrade",
        ],
    },
    "15443": {
        "docker_specs": {"rust_version": "1.84"},
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --package ruff_linter --lib rules::flake8_bandit --no-run"
        ],
        "test_cmd": [
            "cargo test --package ruff_linter --lib rules::flake8_bandit",
        ],
    },
    "15394": {
        "docker_specs": {"rust_version": "1.83"},
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --package ruff_linter --lib rules::flake8_pie --no-run"
        ],
        "test_cmd": [
            "cargo test --package ruff_linter --lib rules::flake8_pie",
        ],
    },
    "15356": {
        "docker_specs": {"rust_version": "1.83"},
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --package ruff_linter --lib rules::pycodestyle --no-run"
        ],
        "test_cmd": [
            "cargo test --package ruff_linter --lib rules::pycodestyle",
        ],
    },
    "15330": {
        "docker_specs": {"rust_version": "1.83"},
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --package ruff_linter --lib rules::eradicate --no-run"
        ],
        "test_cmd": [
            "cargo test --package ruff_linter --lib rules::eradicate",
        ],
    },
    "15309": {
        "docker_specs": {"rust_version": "1.83"},
        "install": ["RUSTFLAGS=-Awarnings cargo test --package ruff_linter --no-run"],
        "test_cmd": [
            "cargo test --package ruff_linter 'f52'",
        ],
    },
}

TOKIO_SPECS = {
    "6724": {
        "docker_specs": {"rust_version": "1.83"},
        "pre_install": _write_cargo_lock_script("tokio-rs__tokio-6724.Cargo.lock"),
        "install": ["RUSTFLAGS=-Awarnings cargo test --locked --test io_write_all_buf --no-fail-fast --no-run"],
        "test_cmd": ["RUSTFLAGS=-Awarnings cargo test --test io_write_all_buf --no-fail-fast"],
    },
    "6838": {
        "docker_specs": {"rust_version": "1.83"},
        "pre_install": _write_cargo_lock_script("tokio-rs__tokio-6838.Cargo.lock"),
        "install": ["RUSTFLAGS=-Awarnings cargo test --locked --test uds_stream --no-fail-fast --no-run"],
        "test_cmd": ["RUSTFLAGS=-Awarnings cargo test --test uds_stream --no-fail-fast"],
    },
    "6752": {
        "docker_specs": {"rust_version": "1.83"},
        "pre_install": _write_cargo_lock_script("tokio-rs__tokio-6752.Cargo.lock"),
        "install": ["RUSTFLAGS=-Awarnings cargo test --locked --test time_delay_queue --no-fail-fast --no-run"],
        "test_cmd": ["RUSTFLAGS=-Awarnings cargo test --test time_delay_queue --no-fail-fast"],
    },
    "4867": {
        "docker_specs": {"rust_version": "1.83"},
        "pre_install": _write_cargo_lock_script("tokio-rs__tokio-4867.Cargo.lock"),
        "install": ["RUSTFLAGS=-Awarnings cargo test --locked --test sync_broadcast --no-fail-fast --no-run"],
        "test_cmd": ["RUSTFLAGS=-Awarnings cargo test --test sync_broadcast --no-fail-fast"],
    },
    "4898": {
        "docker_specs": {"rust_version": "1.83"},
        "pre_install": _write_cargo_lock_script("tokio-rs__tokio-4898.Cargo.lock"),
        "install": [
            'RUSTFLAGS="-Awarnings --cfg tokio_unstable" cargo test --locked --features full --test rt_metrics --no-run'
        ],
        # TODO: 'worker_noop_count' and 'worker_park_count' can fail in docker on macos due to
        # docker's coarse timer resolution. These tests should be skipped in the test command and
        # the PASS_TO_PASS list updated.
        "test_cmd": [
            'RUSTFLAGS="-Awarnings --cfg tokio_unstable" cargo test --features full --test rt_metrics'
        ],
    },
    "6603": {
        "docker_specs": {"rust_version": "1.83"},
        "pre_install": _write_cargo_lock_script("tokio-rs__tokio-6603.Cargo.lock"),
        "install": ["RUSTFLAGS=-Awarnings cargo test --locked --test sync_mpsc --no-fail-fast --no-run"],
        "test_cmd": ["RUSTFLAGS=-Awarnings cargo test --test sync_mpsc --no-fail-fast"],
    },
    "6551": {
        "docker_specs": {"rust_version": "1.83"},
        "pre_install": _write_cargo_lock_script("tokio-rs__tokio-6551.Cargo.lock"),
        "install": [
            'RUSTFLAGS="-Awarnings --cfg tokio_unstable" cargo test --locked --features full --test rt_metrics --no-fail-fast --no-run'
        ],
        "test_cmd": [
            'RUSTFLAGS="-Awarnings --cfg tokio_unstable" cargo test --features full --test rt_metrics --no-fail-fast'
        ],
    },
    "4384": {
        "docker_specs": {"rust_version": "1.83"},
        "pre_install": _write_cargo_lock_script("tokio-rs__tokio-4384.Cargo.lock"),
        # The test file (net_types_unwind.rs) is introduced by the PR and doesn't exist in the base
        # commit, so we install using a related test (net_lookup_host)
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --locked --package tokio --test net_lookup_host --features full --no-fail-fast --no-run"
        ],
        "test_cmd": [
            "RUSTFLAGS=-Awarnings cargo test --package tokio --test net_types_unwind --features full --no-fail-fast"
        ],
    },
    "7139": {
        "docker_specs": {"rust_version": "1.83"},
        "pre_install": _write_cargo_lock_script("tokio-rs__tokio-7139.Cargo.lock"),
        "install": [
            'RUSTFLAGS="-Awarnings --cfg tokio_unstable" cargo test --locked --test fs_file --no-fail-fast --no-run'
        ],
        "test_cmd": [
            'RUSTFLAGS="-Awarnings --cfg tokio_unstable" cargo test --test fs_file --no-fail-fast'
        ],
    },
}

# Tokio specs from Rust-SWE-Bench (semver-versioned instances)
_TOKIO_MULTILINGUAL_VERSIONS = [
    "1.9", "1.8", "1.7", "1.6", "1.5", "1.41", "1.40", "1.4", "1.39", "1.38",
    "1.37", "1.36", "1.35", "1.34", "1.33", "1.32", "1.31", "1.3", "1.29",
    "1.28", "1.26", "1.25", "1.24", "1.23", "1.22", "1.21", "1.20", "1.17",
    "1.16", "1.15", "1.14", "1.12", "1.11", "1.1", "1.0", "0.3",
]
SPECS_TOKIO_MULTILINGUAL = {
    k: {
        "docker_specs": {"rust_version": "1.81.0"},
        "pre_install": [
            r"sed -i 's/#!\[deny(unused_must_use)\]/#![warn(unused_must_use)]/' ./tokio/src/lib.rs",
        ],
        "test_cmd": ["cargo test --no-fail-fast"],
    }
    for k in _TOKIO_MULTILINGUAL_VERSIONS
}
SPECS_TOKIO_MULTILINGUAL["0.2"] = {
    "docker_specs": {"rust_version": "1.81.0"},
    "pre_install": [
        r"sed -i 's/#!\[deny(unused_must_use)\]/#![warn(unused_must_use)]/' ./tokio/src/lib.rs",
        "set +e",
        r"sed -E -i 's/nightly-2019[a-zA-Z0-9_\-]+/1.81.0/' ./rust-toolchain",
        "sed -i 's/security-framework = \"0.2\"/security-framework = \"3.0.0-beta.2\"/' ./tokio-tls/Cargo.toml",
        "set -e",
    ],
    "test_cmd": ["cargo test --no-fail-fast"],
}

COREUTILS_SPECS = {
    "6690": {
        "docker_specs": {"rust_version": "1.81"},
        "install": [
            "cargo test --no-run -- test_cp_cp test_cp_same_file test_cp_multiple_files test_cp_single_file test_cp_no_file",
        ],
        "test_cmd": [
            "cargo test --no-fail-fast -- test_cp_cp test_cp_same_file test_cp_multiple_files test_cp_single_file test_cp_no_file",
        ],
    },
    "6731": {
        "docker_specs": {"rust_version": "1.81"},
        "install": ["cargo test backslash --no-run"],
        "test_cmd": ["cargo test backslash --no-fail-fast"],
    },
    "6575": {
        "docker_specs": {"rust_version": "1.81"},
        "install": ["cargo test cksum --no-run"],
        "test_cmd": ["cargo test cksum --no-fail-fast"],
    },
    "6682": {
        "docker_specs": {"rust_version": "1.81"},
        "install": ["cargo test mkdir --no-run"],
        "test_cmd": ["cargo test mkdir --no-fail-fast"],
    },
    "6377": {
        "docker_specs": {"rust_version": "1.81"},
        "install": ["cargo test test_env --no-run"],
        "test_cmd": ["cargo test test_env --no-fail-fast"],
    },
}

NUSHELL_SPECS = {
    "13246": {
        "docker_specs": {"rust_version": "1.77"},
        "install": ["cargo test -p nu-command --no-run --test main find::"],
        "build": ["cargo build"],
        "test_cmd": ["cargo test -p nu-command --no-fail-fast --test main find::"],
    },
    "12950": {
        "docker_specs": {"rust_version": "1.77"},
        "install": ["cargo test external_arguments --no-run"],
        "test_cmd": ["cargo test external_arguments --no-fail-fast"],
    },
    "12901": {
        "docker_specs": {"rust_version": "1.77"},
        "install": ["cargo test --no-run shell::env"],
        "test_cmd": ["cargo test --no-fail-fast shell::env"],
    },
    "13831": {
        "docker_specs": {"rust_version": "1.79"},
        "install": ["cargo test -p nu-command --no-run split_column"],
        "build": ["cargo build"],
        "test_cmd": ["cargo test -p nu-command --no-fail-fast split_column"],
    },
    "13605": {
        "docker_specs": {"rust_version": "1.78"},
        "install": ["cargo test -p nu-command --no-run ls::"],
        "build": ["cargo build"],
        "test_cmd": ["cargo test -p nu-command --no-fail-fast ls::"],
    },
    "10405": {
        "docker_specs": {"rust_version": "1.79"},
        "install": ["cargo test -p nu-parser --no-run"],
        "build": ["cargo build"],
        "test_cmd": ["cargo test -p nu-parser --no-fail-fast "],
    },
    "13357": {
        "docker_specs": {"rust_version": "1.79"},
        "install": ["cargo test --no-run"],
        "build": ["cargo build"],
        "test_cmd": ["cargo test --no-fail-fast"],
    },
    "11169" : {
        "docker_specs": {"rust_version": "1.74"},
        "install": ["cargo test --no-run"],
        "build": ["cargo build"],
        "test_cmd": ["cargo test --no-fail-fast"],
    },
    None: {
        "docker_specs": {"rust_version": "1.79"},
        "install": ["cargo test --no-run"],
        "build": ["cargo build"],
        "test_cmd": ["cargo test --no-fail-fast"],
    },
}

AXUM_SPECS = {
    "2096": {
        "docker_specs": {"rust_version": "1.83"},
        # Without a committed Cargo.lock, Cargo resolves transitive dependencies to their latest
        # semver-compatible versions, which may have raised their Minimum Supported Rust Version
        # (MSRV) above our Rust version. We use a fixed Cargo.lock to pin all dependency versions
        # and avoid MSRV conflicts.
        "pre_install": _write_cargo_lock_script("tokio-rs__axum-2096.Cargo.lock"),
        "install": ["RUSTFLAGS=-Awarnings cargo test --locked --package axum --lib --no-run"],
        "test_cmd": [
            "RUSTFLAGS=-Awarnings cargo test --package axum --lib -- routing::tests::fallback"
        ],
    },
    "1934": {
        "docker_specs": {"rust_version": "1.83"},
        "pre_install": _write_cargo_lock_script("tokio-rs__axum-1934.Cargo.lock"),
        "install": ["RUSTFLAGS=-Awarnings cargo test --locked --package axum --lib --no-run"],
        "test_cmd": [
            "RUSTFLAGS=-Awarnings cargo test --package axum --lib -- routing::tests::fallback"
        ],
    },
    # All tests for 1730 are PASS_TO_PASS since it tests compilation
    "1730": {
        "docker_specs": {"rust_version": "1.83"},
        "pre_install": _write_cargo_lock_script("tokio-rs__axum-1730.Cargo.lock"),
        "install": ["RUSTFLAGS=-Awarnings cargo test --locked --package axum --lib --no-run"],
        "test_cmd": [
            "RUSTFLAGS=-Awarnings cargo test --package axum --lib -- routing::tests::mod state"
        ],
    },
    "1119": {
        "docker_specs": {"rust_version": "1.83"},
        "pre_install": _write_cargo_lock_script("tokio-rs__axum-1119.Cargo.lock"),
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --locked --package axum --lib slash --no-run"
        ],
        "test_cmd": ["RUSTFLAGS=-Awarnings cargo test --package axum --lib slash"],
    },
    "734": {
        "docker_specs": {"rust_version": "1.83"},
        "pre_install": _write_cargo_lock_script("tokio-rs__axum-734.Cargo.lock"),
        "install": ["RUSTFLAGS=-Awarnings cargo test --locked --package axum --lib --no-run"],
        "test_cmd": [
            "RUSTFLAGS=-Awarnings cargo test --package axum --lib -- routing::tests::head"
        ],
    },
    "691": {
        "docker_specs": {"rust_version": "1.83"},
        "pre_install": _write_cargo_lock_script("tokio-rs__axum-691.Cargo.lock"),
        "install": ["RUSTFLAGS=-Awarnings cargo test --locked --package axum --lib --no-run"],
        "test_cmd": [
            "RUSTFLAGS=-Awarnings cargo test --package axum --lib -- routing::tests::nest::nesting_router_at_root --exact"
        ],
    },
    "682": {
        "docker_specs": {"rust_version": "1.83"},
        "pre_install": _write_cargo_lock_script("tokio-rs__axum-682.Cargo.lock"),
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --locked --package axum --lib trailing --no-run"
        ],
        "test_cmd": [
            "RUSTFLAGS=-Awarnings cargo test --package axum --lib trailing -- with_trailing_slash_post without_trailing_slash_post"
        ],
    },
    "412": {
        "docker_specs": {"rust_version": "1.56"},
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --locked --package axum --no-run"
        ],
        "test_cmd": [
            "RUSTFLAGS=-Awarnings cargo test --package axum --no-fail-fast"
        ],
    },
    "3059": {
        "docker_specs": {"rust_version": "1.83"},
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --locked --package axum --no-run"
        ],
        "test_cmd": [
            "RUSTFLAGS=-Awarnings cargo test --package axum --no-fail-fast"
        ],
    },
    "1189": {
        "docker_specs": {"rust_version": "1.62"},
        "install": [
            "RUSTFLAGS=-Awarnings cargo test --locked --package axum --no-run"
        ],
        "test_cmd": [
            "RUSTFLAGS=-Awarnings cargo test --package axum --no-fail-fast"
        ],
    },
}

# ===========================================================================
# Specs from Rust-SWE-Bench (semver-versioned instances)
# ===========================================================================

SPECS_SERDE = {
    k: {
        "docker_specs": {"rust_version": "nightly"},
        "test_cmd": [_TEST_CARGO],
    }
    for k in ["1.21", "1.20", "1.19"]
}
SPECS_SERDE.update({
    k: {
        "docker_specs": {"rust_version": "nightly"},
        "test_cmd": ["cd test_suite && cargo test --features unstable"],
    }
    for k in ["1.18", "1.17", "1.16"]
})

SPECS_PROC_MACRO2 = {
    k: {
        "docker_specs": {"rust_version": "1.81.0"},
        "test_cmd": [_TEST_CARGO],
    }
    for k in ["1.0", "0.4", "0.3", "0.2", "0.1"]
}

SPECS_BITFLAGS = {
    k: {
        "docker_specs": {"rust_version": "1.81.0"},
        "test_cmd": [_TEST_CARGO],
    }
    for k in ["2.5", "2.4", "2.3", "2.2", "2.1", "2.0", "1.2"]
}
SPECS_BITFLAGS["1.3"] = {
    "docker_specs": {"rust_version": "1.81.0"},
    "pre_install": [
        r"""sed -i '/\[dependencies\]/a serde = { version = "1.0.210", features = ["derive"] }' Cargo.toml""",
        r"""sed -i 's/serde_json = "1.0"/serde_json = "1.0.69"/' Cargo.toml""",
        r"""sed -i 's/default = \[\]/default = ["derive"]/' Cargo.toml""",
        r"""sed -i '/example_generated = \[\]/i derive = ["serde/derive"]' Cargo.toml""",
    ],
    "test_cmd": [_TEST_CARGO],
}

# arrow-rs: group by which Cargo.toml patches are needed
SPECS_ARROW = {
    k: {
        "docker_specs": {"rust_version": "1.81.0"},
        "pre_install": [
            "pip install pyarrow",
            "git submodule update --init",
        ],
        "test_cmd": [_TEST_CARGO],
    }
    for k in ["53.3", "53.2", "53.0", "52.2", "52.1", "52.0", "51.0", "50.0"]
}
SPECS_ARROW.update({
    k: {
        "docker_specs": {"rust_version": "1.81.0"},
        "pre_install": [
            r"""sed -i 's/ahash = { version = "0.8"/ahash = { version = "0.8.8"/' ./arrow/Cargo.toml""",
            r"""sed -i 's/proc-macro2 = { version = "=1\.0\.[0-9]\+"/proc-macro2 = { version = "=1.0.75"/' ./arrow-flight/gen/Cargo.toml""",
            "git submodule update --init",
        ],
        "test_cmd": [_TEST_CARGO],
    }
    for k in ["49.0", "48.0", "47.0"]
})
SPECS_ARROW.update({
    k: {
        "docker_specs": {"rust_version": "1.81.0"},
        "pre_install": [
            r"""sed -i 's/proc-macro2 = { version = "=1\.0\.[0-9]\+"/proc-macro2 = { version = "=1.0.75"/' ./arrow-flight/gen/Cargo.toml""",
            "git submodule update --init",
        ],
        "test_cmd": [_TEST_CARGO],
    }
    for k in ["46.0", "45.0", "40.0", "39.0", "38.0", "37.0", "36.0", "35.0"]
})
SPECS_ARROW.update({
    k: {
        "docker_specs": {"rust_version": "1.81.0"},
        "pre_install": [
            r"""sed -i 's/proc-macro2 = { version = "=1\.0\.[0-9]\+"/proc-macro2 = { version = "=1.0.75"/' ./arrow-flight/Cargo.toml""",
            "git submodule update --init",
        ],
        "test_cmd": [_TEST_CARGO],
    }
    for k in [
        "34.0", "33.0", "32.0", "31.0", "30.0", "29.0", "28.0", "27.0", "26.0",
        "25.0", "24.0", "21.0", "20.0", "19.0", "18.0", "17.0", "16.0", "15.0",
        "14.0", "13.0", "11.1", "11.0", "10.0", "9.0", "8.0", "7.0",
    ]
})
SPECS_ARROW.update({
    k: {
        "docker_specs": {"rust_version": "1.81.0"},
        "pre_install": [
            r"""sed -i 's/proc-macro2 = "=1\.0\.[0-9]\+"/proc-macro2 = "=1.0.75"/' ./arrow-flight/Cargo.toml""",
            "git submodule update --init",
        ],
        "test_cmd": [_TEST_CARGO],
    }
    for k in ["0.8", "0.6", "0.3"]
})

SPECS_SPIN = {
    "3.2": {
        "docker_specs": {"rust_version": "1.81.0"},
        "pre_install": [
            "rustup target add wasm32-wasip1 && rustup target add wasm32-unknown-unknown",
            "rustup target add wasm32-wasi",
            "cargo update",
            "apt update",
            "apt install -y pkg-config libssl-dev",
        ],
        # PKG_CONFIG_PATH must be set in the same shell that runs make
        "test_cmd": [
            "export PKG_CONFIG_PATH=/usr/lib/x86_64-linux-gnu/pkgconfig:${PKG_CONFIG_PATH:-} && make test-unit test-integration"
        ],
    }
}

SPECS_SYSINFO = {
    k: {
        "docker_specs": {"rust_version": "1.74"},
        "test_cmd": ["cargo test --no-fail-fast"],
    }
    for k in [
        "0.8", "0.6", "0.30", "0.32", "0.31", "0.29", "0.28", "0.27", "0.26",
        "0.24", "0.23", "0.22", "0.21", "0.2", "0.18", "0.17", "0.16", "0.15",
        "0.14", "0.13", "0.11", "0.10",
    ]
}

SPECS_REGEX = {
    k: {
        "docker_specs": {"rust_version": "1.81.0"},
        "test_cmd": ["./test"],
    }
    for k in ["1.2", "1.3", "1.4", "1.5", "1.6", "1.7", "1.8", "1.9", "1.10"]
}
SPECS_REGEX.update({
    k: {
        "docker_specs": {"rust_version": "1.24.1"},
        "test_cmd": [_TEST_CARGO],
    }
    for k in ["0.1", "0.2", "1.0", "1.1"]
})

SPECS_SYN = {
    k: {
        "docker_specs": {"rust_version": "1.81.0"},
        "pre_install": [
            "apt update",
            "apt install -y pkg-config libssl-dev",
        ],
        # PKG_CONFIG_PATH must be set in the same shell that invokes cargo
        "test_cmd": [
            "export PKG_CONFIG_PATH=/usr/lib/x86_64-linux-gnu/pkgconfig:${PKG_CONFIG_PATH:-} && "
            + _TEST_CARGO
        ],
    }
    for k in ["1.0", "2.0"]
}

SPECS_RAYON = {
    "1.6": {
        "docker_specs": {"rust_version": "nightly"},
        "test_cmd": ["cargo test --all --no-fail-fast --all-features"],
    }
}

SPECS_INDEXMAP = {
    k: {
        "docker_specs": {"rust_version": "1.81.0"},
        "test_cmd": [_TEST_CARGO],
    }
    for k in ["2.2", "1.8", "1.6", "1.4", "1.2", "1.1", "0.4", "0.3", "0.2"]
}

SPECS_CROSSBEAM = {
    k: {
        "docker_specs": {"rust_version": "nightly"},
        "test_cmd": [_TEST_CARGO],
    }
    for k in ["0.8", "0.7", "0.6", "0.5", "0.4", "0.3", "0.2", "0.1"]
}

SPECS_RAND = {
    k: {
        "docker_specs": {"rust_version": "1.81.0"},
        "test_cmd": [r'export RUSTFLAGS="-Awarnings -Auseless_deprecated" && cargo test --all --no-fail-fast'],
    }
    for k in ["0.9", "0.8", "0.7", "0.6", "0.5"]
}

SPECS_LOG = {
    k: {
        "docker_specs": {"rust_version": "1.81.0"},
        "test_cmd": [r'export RUSTFLAGS="-Awarnings" && cargo test --all --no-fail-fast --all-features'],
    }
    for k in ["0.4", "0.3"]
}

SPECS_HYPER = {
    k: {
        "docker_specs": {"rust_version": "1.81.0"},
        "test_cmd": [_TEST_CARGO],
    }
    for k in ["1.5", "1.4", "1.3", "1.2", "1.1", "1.0"]
}

SPECS_DENO = {
    "2.1": {
        "docker_specs": {"rust_version": "1.83.0"},
        "pre_install": [
            "apt install -y lsb-release wget software-properties-common gnupg",
            "git submodule update --init --recursive",
            "wget https://apt.llvm.org/llvm.sh",
            "chmod +x llvm.sh",
            "./llvm.sh 17",
            "apt install --install-recommends -y cmake libglib2.0-dev",
            "apt install -y protobuf-compiler",
            "apt-get update",
            "apt-get install -y python3",
            'ln -sf "$(which python3)" /usr/bin/python',
        ],
        "test_cmd": [
            "cargo test -vv",
            "target/debug/deno test -A --unstable --lock=tools/deno.lock.json --config tests/config/deno.json tests/unit",
        ],
    }
}

# clap uses a permissive log parser (search vs match); no version-specific specs known
SPECS_CLAP = {
    None: {
        "docker_specs": {"rust_version": "1.81"},
        "test_cmd": [_TEST_CARGO],
    }
}

# ===========================================================================
# Additional custom repos
# ===========================================================================

SPECS_APTOS = {
    "16152": {'build': [], 
           'test_cmd': 'ulimit -s unlimited && RUST_MIN_STACK=67108864 RUST_TEST_THREADS=1 cargo test -p move-compiler-v2 -p move-compiler-v2-transactional-tests --all-features -- --nocapture', 
           'pre_install': ['apt-get update -y', 'apt-get install -y --no-install-recommends build-essential binutils lld clang cmake pkg-config libssl-dev libclang-dev protobuf-compiler curl'],
            'docker_specs': {'rust_version': '1.86.0'}, 'log_parser_name': 'cargo', 'no_test_directives': True}
}

# NOTE: This works for unicode-org__icu4x-6776 under QEMU, other icu4x instances may require different toolchain versions or additional install/test steps
SPECS_ICU4X = {
    "6776": {'build': [], 'test_cmd': 'cargo test -p ixdtf -- --nocapture',
            'pre_install': ['apt-get update -y', 'apt-get install -y clang'],
            'docker_specs': {'rust_version': '1.85'}, 'log_parser_name': 'cargo', 'no_test_directives': True}
}


SPECS_RUSTBENCH_GENERIC = {
    None: {
        "docker_specs": {"rust_version": "1.88"},
        "install": ["cargo test --workspace --all-targets --no-run --no-fail-fast"],
        "test_cmd": ["cargo test --workspace --all-targets --no-fail-fast"],
    }
}



_ASYNC_GRAPHQL_PR1559_FEATURES = (
    "dynamic-schema,tempfile,graphiql,playground,altair,dataloader,"
    "apollo_persisted_queries,apollo_tracing,bson,chrono,chrono-duration,"
    "chrono-tz,iso8601,log,time,uuid,string_number,email-validator,"
    "password-strength-validator,url,tokio"
)

SPECS_ASYNC_GRAPHQL = {
    "10": {
        "docker_specs": {"rust_version": "1.42.0"},
        "install": ["cargo test -p async-graphql --all-features --no-run --no-fail-fast"],
        "test_cmd": ["cargo test -p async-graphql --all-features --no-fail-fast"],
    },
    "170": {
        "docker_specs": {"rust_version": "1.52.0"},
        "install": ["cargo test -p async-graphql --all-features --no-run --no-fail-fast"],
        "test_cmd": ["cargo test -p async-graphql --all-features --no-fail-fast"],
    },
    "1491": {
        "docker_specs": {"rust_version": "1.76.0"},
        "install": ["cargo test -p async-graphql --all-features --no-run --no-fail-fast"],
        "test_cmd": ["cargo test -p async-graphql --all-features --no-fail-fast"],
    },
    "1524": {
        "docker_specs": {"rust_version": "1.78.0"},
        "install": ["cargo test -p async-graphql --all-features --no-run --no-fail-fast"],
        "test_cmd": ["cargo test -p async-graphql --all-features --no-fail-fast"],
    },
    "1559": {
        "docker_specs": {"rust_version": "1.79.0"},
        "install": ["cargo test -p async-graphql --all-features --no-run --no-fail-fast"],
        "test_cmd": ["cargo test -p async-graphql --all-features --no-fail-fast"],
    },
    "562": {
        "docker_specs": {"rust_version": "1.53.0"},
        "install": ["cargo test -p async-graphql --all-features --no-run --no-fail-fast"],
        "test_cmd": ["cargo test -p async-graphql --all-features --no-fail-fast"],
    },
    "574": {
        "docker_specs": {"rust_version": "1.53.0"},
        "install": ["cargo test -p async-graphql --all-features --no-run --no-fail-fast"],
        "test_cmd": ["cargo test -p async-graphql --all-features --no-fail-fast"],
    },
    "584": {
        "docker_specs": {"rust_version": "1.53.0"},
        "install": ["cargo test -p async-graphql --all-features --no-run --no-fail-fast"],
        "test_cmd": ["cargo test -p async-graphql --all-features --no-fail-fast"],
    },
    "741": {
        "docker_specs": {"rust_version": "1.57.0"},
        "install": ["cargo test -p async-graphql --all-features --no-run --no-fail-fast"],
        "test_cmd": ["cargo test -p async-graphql --all-features --no-fail-fast"],
    },
    "1043": {
        "docker_specs": {"rust_version": "1.63.0"},
        "install": ["cargo test -p async-graphql --all-features --no-run --no-fail-fast"],
        "test_cmd": ["cargo test -p async-graphql --all-features --no-fail-fast"],
    },
    "1048": {
        "docker_specs": {"rust_version": "1.63.0"},
        "install": ["cargo test -p async-graphql --all-features --no-run --no-fail-fast"],
        "test_cmd": ["cargo test -p async-graphql --all-features --no-fail-fast"],
    },
    "1099": {
        "docker_specs": {"rust_version": "1.64.0"},
        "install": ["cargo test -p async-graphql --all-features --no-run --no-fail-fast"],
        "test_cmd": ["cargo test -p async-graphql --all-features --no-fail-fast"],
    },
    "1228": {
        "docker_specs": {"rust_version": "1.67.0"},
        "install": ["cargo test -p async-graphql --all-features --no-run --no-fail-fast"],
        "test_cmd": ["cargo test -p async-graphql --all-features --no-fail-fast"],
    },
    "1346": {
        "docker_specs": {"rust_version": "1.71.0"},
        "install": ["cargo test -p async-graphql --all-features --no-run --no-fail-fast"],
        "test_cmd": ["cargo test -p async-graphql --all-features --no-fail-fast"],
    },
    "1559": {
        "docker_specs": {"rust_version": "1.88"},
        "install": [
            f"cargo test -p async-graphql --features "
            f"'{_ASYNC_GRAPHQL_PR1559_FEATURES}' --no-run --no-fail-fast"
        ],
        "test_cmd": [
            f"cargo test -p async-graphql --features "
            f"'{_ASYNC_GRAPHQL_PR1559_FEATURES}' --no-fail-fast"
        ],
    },
    None: {
        "docker_specs": {"rust_version": "1.88"},
        # --all-features safely enables every feature *defined* at that
        # commit (no "feature not found" errors, unlike a hardcoded list).
        # Default features don't pull in tokio/websocket which are needed
        # to compile integration tests like subscription_websocket_graphql_ws.
        "install": ["cargo test -p async-graphql --all-features --no-run --no-fail-fast"],
        "test_cmd": ["cargo test -p async-graphql --all-features --no-fail-fast"],
    },
}

SPECS_COREUTILS_PLUS_PLUS = {
    "8478": {'build': ['cargo build --workspace --tests --exclude uu_chcon --exclude uu_runcon --locked'], 
             'test_cmd': 'cargo test --workspace --exclude uu_chcon --exclude uu_runcon -- --nocapture --test-threads=1', 
             'pre_install': ['cargo fetch --locked'], 'docker_specs': {'rust_version': '1.91.0'}, 
             'log_parser_name': 'cargo', 'no_test_directives': True},
}

# ===========================================================================
# Per-benchmark groupings
# ===========================================================================


def _merge_benchmark_specs(*benchmark_dicts: dict[str, dict]) -> dict[str, dict]:
    """Flatten per-benchmark spec dicts into a single repo -> {version: spec}."""
    merged: dict[str, dict] = {}
    for bm in benchmark_dicts:
        for repo, specs in bm.items():
            merged.setdefault(repo, {}).update(specs)
    return merged


RSCORE_SWE_BENCH_SPECS: dict[str, dict] = {
    "burntsushi/ripgrep": SPECS_RIPGREP,
    "sharkdp/bat": SPECS_BAT,
    "astral-sh/ruff": SPECS_RUFF,
    "tokio-rs/tokio": TOKIO_SPECS,
    "uutils/coreutils": COREUTILS_SPECS,
    "nushell/nushell": NUSHELL_SPECS,
    "tokio-rs/axum": AXUM_SPECS,
}

SWE_BENCH_MULTILINGUAL_SPECS: dict[str, dict] = {
    "tokio-rs/tokio": SPECS_TOKIO_MULTILINGUAL,
}


# SWE-bench Plus-Plus (TuringEnterprises). 25 Rust instances span 22 repos;
# the first three below are the originally-selected instances with hand-
# tuned specs, the rest cover the remaining 19 plus-plus Rust repos with
# the generic rust 1.88 + workspace fallback. Per-repo tuning can be added
# as specific instances reveal issues.
_PLUS_PLUS_RUST_EXTRA = {
    None: SPECS_RUSTBENCH_GENERIC[None],
}
SWE_BENCH_PLUS_PLUS_SPECS: dict[str, dict] = {
    "aptos-labs/aptos-core": SPECS_APTOS,            # 16152
    "unicode-org/icu4x": SPECS_ICU4X,                # 6776
    "uutils/coreutils": SPECS_COREUTILS_PLUS_PLUS,   # 8478
    # Plus-plus Rust subset, full coverage
    "0xMiden/miden-base":                                _PLUS_PLUS_RUST_EXTRA,
    "A2-ai/rv":                                          _PLUS_PLUS_RUST_EXTRA,
    "AeneasVerif/charon":                                _PLUS_PLUS_RUST_EXTRA,
    "AmmarAbouZor/tui-journal":                          _PLUS_PLUS_RUST_EXTRA,
    "GothenburgBitFactory/taskchampion-sync-server":     _PLUS_PLUS_RUST_EXTRA,
    "OpenZeppelin/stellar-contracts":                    _PLUS_PLUS_RUST_EXTRA,
    "Quantco/pixi-pack":                                 _PLUS_PLUS_RUST_EXTRA,
    "amtep/tiger":                                       _PLUS_PLUS_RUST_EXTRA,
    "bodo-run/yek":                                      _PLUS_PLUS_RUST_EXTRA,
    "dtolnay/cxx":                                       _PLUS_PLUS_RUST_EXTRA,
    "ducaale/xh":                                        _PLUS_PLUS_RUST_EXTRA,
    "gleam-lang/gleam":                                  _PLUS_PLUS_RUST_EXTRA,
    "hirosystems/clarinet":                              _PLUS_PLUS_RUST_EXTRA,
    "influxdata/influxdb":                               _PLUS_PLUS_RUST_EXTRA,
    "max-heller/mdbook-pandoc":                          _PLUS_PLUS_RUST_EXTRA,
    "rust-lang/cargo":                                   _PLUS_PLUS_RUST_EXTRA,
    "rust-lang/mdBook":                                  _PLUS_PLUS_RUST_EXTRA,
    "thomasschafer/scooter":                             _PLUS_PLUS_RUST_EXTRA,
    "zizmorcore/zizmor":                                 _PLUS_PLUS_RUST_EXTRA,
}


RUST_SWE_BENCH_SPECS: dict[str, dict] = {
    "serde-rs/serde": _adapt_rustsb_specs(rustsb_constants.SPECS_SERDE),
    "dtolnay/proc-macro2": _adapt_rustsb_specs(rustsb_constants.SPECS_PROC_MACRO2),
    "bitflags/bitflags": _adapt_rustsb_specs(rustsb_constants.SPECS_BITFLAGS),
    "apache/arrow-rs": _adapt_rustsb_specs(rustsb_constants.SPECS_ARROW),
    "asterinas/asterinas": _adapt_rustsb_specs(rustsb_constants.SPECS_ASTERINAS),
    "fermyon/spin": _adapt_rustsb_specs(rustsb_constants.SPECS_SPIN),
    "GuillaumeGomez/sysinfo": _adapt_rustsb_specs(rustsb_constants.SPECS_SYSINFO),
    "rayon-rs/rayon": _adapt_rustsb_specs(rustsb_constants.SPECS_RAYON),
    "rust-lang/regex": _adapt_rustsb_specs(rustsb_constants.SPECS_REGEX),
    "dtolnay/syn": _adapt_rustsb_specs(rustsb_constants.SPECS_SYN),
    "rust-random/rand": _adapt_rustsb_specs(rustsb_constants.SPECS_RAND),
    "rust-lang/log": _adapt_rustsb_specs(rustsb_constants.SPECS_LOG),
    "tokio-rs/tokio": _adapt_rustsb_specs(rustsb_constants.SPECS_TOKIO),
    "indexmap-rs/indexmap": _adapt_rustsb_specs(rustsb_constants.SPECS_INDEXMAP),
    "crossbeam-rs/crossbeam": _adapt_rustsb_specs(rustsb_constants.SPECS_CROSSBEAM),
    "hyperium/hyper": _adapt_rustsb_specs(rustsb_constants.SPECS_HYPER),
    "denoland/deno": _adapt_rustsb_specs(rustsb_constants.SPECS_DENO),
}
RUST_SWE_BENCH_SPECS.update({
    "tokio-rs/axum": {
        **AXUM_SPECS,
        None: {
            "docker_specs": {"rust_version": "1.88"},
            "install": ["cargo test -p axum --all-features --no-run --no-fail-fast"],
            "test_cmd": ["cargo test -p axum --all-features --no-fail-fast"],
        },
    },
    "async-graphql/async-graphql": SPECS_ASYNC_GRAPHQL,
    "nushell/nushell": NUSHELL_SPECS,
})

# rust-swe-bench (user2f86/rustbench) wide-coverage additions. The 500-row
# dataset spans 34 repos; the 17 repos listed above cover the original 38
# selected instances, and the 26 repos below are everything else in the
# dataset that previously fell through to the generic SPECS_RUSTBENCH_GENERIC
# only when an instance happened to NOT carry a benchmark tag. With these
# entries the harness can build / route instances from any rust-sb repo,
# benchmark-tagged or not. Per-repo tuning (real `rust_version`, narrower
# test_cmd) can be layered on incrementally as instances fail; the generic
# rust 1.88 + workspace-tests fallback at least gets cargo + miri sysroot
# bootstrapping right, which is the hard part.
#
# Repo names match how the dataset stores them (case-sensitive). Note the
# capital-B `BurntSushi/ripgrep`: rscore-swe-bench has a separate
# lowercase `burntsushi/ripgrep`, so both casings coexist intentionally.
_RUST_SWE_BENCH_EXTRA = {
    None: SPECS_RUSTBENCH_GENERIC[None],
}
RUST_SWE_BENCH_SPECS.update({
    "BurntSushi/ripgrep":           _RUST_SWE_BENCH_EXTRA,   # 7 instances
    "ast-grep/ast-grep":            _RUST_SWE_BENCH_EXTRA,   # 6
    "axodotdev/cargo-dist":         _RUST_SWE_BENCH_EXTRA,   # 10
    "aya-rs/aya":                   _RUST_SWE_BENCH_EXTRA,   # 6
    "bevyengine/bevy":              _RUST_SWE_BENCH_EXTRA,   # 46
    "bincode-org/bincode":          _RUST_SWE_BENCH_EXTRA,   # 8
    "biomejs/biome":                _RUST_SWE_BENCH_EXTRA,   # 53
    "boa-dev/boa":                  _RUST_SWE_BENCH_EXTRA,   # 49
    "cargo-generate/cargo-generate":_RUST_SWE_BENCH_EXTRA,   # 12
    "chronotope/chrono":            _RUST_SWE_BENCH_EXTRA,   # 17
    "clap-rs/clap":                 SPECS_CLAP,              # was defined but never wired
    "dtolnay/async-trait":          _RUST_SWE_BENCH_EXTRA,   # 9
    "google/autocxx":               _RUST_SWE_BENCH_EXTRA,   # 5
    "imsnif/bandwhich":             _RUST_SWE_BENCH_EXTRA,   # 2
    "killercup/cargo-edit":         _RUST_SWE_BENCH_EXTRA,   # 11
    "mozilla/cbindgen":             _RUST_SWE_BENCH_EXTRA,   # 14
    "rcoh/angle-grinder":           _RUST_SWE_BENCH_EXTRA,   # 3
    "rinja-rs/askama":              _RUST_SWE_BENCH_EXTRA,   # 25
    "rust-fuzz/cargo-fuzz":         _RUST_SWE_BENCH_EXTRA,   # 6
    "rust-lang/cc-rs":              _RUST_SWE_BENCH_EXTRA,   # 8
    "rust-lang/chalk":              _RUST_SWE_BENCH_EXTRA,   # 7
    "sagiegurari/cargo-make":       _RUST_SWE_BENCH_EXTRA,   # 2
    "sharkdp/fd":                   _RUST_SWE_BENCH_EXTRA,   # 12
    "starkware-libs/cairo":         _RUST_SWE_BENCH_EXTRA,   # 9
    "tokio-rs/bytes":               _RUST_SWE_BENCH_EXTRA,   # 22
    "tokio-rs/tracing":             _RUST_SWE_BENCH_EXTRA,   # 13
    "tracel-ai/burn":               _RUST_SWE_BENCH_EXTRA,   # 14
})

# Benchmark-keyed mapping: benchmark_name -> repo -> {version_or_None: spec}.
# Use this when an instance carries a "benchmark" field so the lookup respects
# the benchmark-repo-version hierarchy instead of the flattened repo-version view.
MAP_BENCHMARK_REPO_VERSION_TO_SPECS_RUST: dict[str, dict[str, dict]] = {
    "rscore-swe-bench": RSCORE_SWE_BENCH_SPECS,
    "swe-bench-multilingual": SWE_BENCH_MULTILINGUAL_SPECS,
    "swe-bench-plus-plus": SWE_BENCH_PLUS_PLUS_SPECS,
    "rust-swe-bench": RUST_SWE_BENCH_SPECS,
}


MAP_REPO_VERSION_TO_SPECS_RUST = _merge_benchmark_specs(
    RSCORE_SWE_BENCH_SPECS,
    SWE_BENCH_MULTILINGUAL_SPECS,
    SWE_BENCH_PLUS_PLUS_SPECS,
    RUST_SWE_BENCH_SPECS,
)

MAP_REPO_TO_INSTALL_RUST = {}
