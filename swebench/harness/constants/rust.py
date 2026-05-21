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
        "install": ["cargo test -p nu-command -p nu-parser --no-run"],
        "build": ["cargo build"],
        "test_cmd": ["cargo test -p nu-command -p nu-parser --no-fail-fast"],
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

# Toolchain version from aptos-labs/aptos-core rust-toolchain.toml
# TODO: huge storage burden on this repo
SPECS_APTOS = {
    None: {
        "docker_specs": {"rust_version": "1.93.1"},
        "pre_install": [
            # hidapi v1.5.0 (transitive dep) requires libudev at build time
            "apt-get update && apt-get install -y libudev-dev",
            #aptos requires some system libraries
            "apt-get install -y libdw-dev clang libclang-dev llvm-dev",
        ],
        "test_cmd": ["cargo test --no-fail-fast --workspace"],
    }
}

# Toolchain version from unicode-org/icu4x rust-toolchain.toml
# NOTE: This works for unicode-org__icu4x-6776 under QEMU, other icu4x instances may require different toolchain versions or additional install/test steps
SPECS_ICU4X = {
    None: {
        "docker_specs": {"rust_version": "1.95"},
        "test_cmd": ["cargo test --no-fail-fast -p ixdtf"],
    }
}

# Generic None-fallback for rustbench repos without per-repo tuning.
# 1.88 is needed because current transitive deps (time-macros 0.2.27 needs
# edition2024 = rustc 1.85+; time 0.3.47 needs 1.88+) won't compile on older.
# Skipping --locked because rustbench's Cargo.lock files are too old for 1.88.
SPECS_RUSTBENCH_GENERIC = {
    None: {
        "docker_specs": {"rust_version": "1.88"},
        "install": ["cargo test --workspace --all-targets --no-run --no-fail-fast"],
        "test_cmd": ["cargo test --workspace --all-targets --no-fail-fast"],
    }
}

# async-graphql rustbench instances: avoid building the actix-web integration
# crate, which can fail to compile due to missing ws feature on actix-http.
# PR-1559's hand-tuned feature list (kept verbatim because it's known to
# work for that PR — older PRs error with "package 'async-graphql' does
# not contain this feature: altair" when these are forced).
_ASYNC_GRAPHQL_PR1559_FEATURES = (
    "dynamic-schema,tempfile,graphiql,playground,altair,dataloader,"
    "apollo_persisted_queries,apollo_tracing,bson,chrono,chrono-duration,"
    "chrono-tz,iso8601,log,time,uuid,string_number,email-validator,"
    "password-strength-validator,url,tokio"
    # NOTE: dataset has a P2P entry for the `extensions::tracing::Tracing`
    # doctest at src/extensions/tracing.rs (line 24). That doctest exists
    # only when `tracing` is enabled, but enabling `tracing` at PR-1559's
    # base commit breaks compile — code is feature-gated on `tracing` but
    # references the `tracing` crate via an alias (`tracinglib`) so cargo
    # errors with `could not find tracing`. Leaving the feature off; the
    # net effect is 1 benign P2P "failure" (the doctest never runs) which
    # leaves the instance unresolved instead of resolved. To actually run
    # this doctest we'd need to patch the alias or vendor the original
    # Cargo.toml — both bigger asks than the lockfile fixture pattern.
)

# None fallback: just use default features. Across the 13 rust-sb
# async-graphql versions (3.0/4.0/5.0/6.0/7.0) the per-PR feature set
# diverges, so anything we hard-code beyond defaults will break some
# subset. Defaults are stable across versions and let cargo pick what
# the package supports at that commit.
# Tried per-major rust_version downgrades for v1.x/4.x/5.x/6.x — that
# made it worse: most modern async-graphql deps now require Cargo feature
# `edition2024` (stabilized in rust 1.85), so anything <1.85 errors out
# at dep resolution. v1.x/4.x/5.x/6.x async-graphql therefore can't be
# reproduced cleanly without freezing the original-era ecosystem
# (deeper than a one-liner spec change). Sticking with rust 1.88 +
# --all-features as the None fallback; PR-1559 keeps its hand-tuned list.
SPECS_ASYNC_GRAPHQL = {
    #possibly need to update this for the PR574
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

# uutils/coreutils-8478 (one of the three plus-plus rust instances we run).
# coreutils is a cargo workspace; test the whole workspace so feature-gated
# crates are exercised. rustc 1.85 covers the toolchain needed by current
# stable coreutils (MSRV 1.81 as of 2024-11) plus edition2024 transitive deps.
SPECS_COREUTILS_PLUS_PLUS = {
    "8478": {
        "docker_specs": {"rust_version": "1.85"},
        "test_cmd": ["cargo test --workspace --no-fail-fast"],
    },
}

# ===========================================================================
# Per-benchmark groupings
# ===========================================================================
#
# Per-benchmark dicts map: repo -> {version_or_None: spec}. They are merged
# into the flat MAP_REPO_VERSION_TO_SPECS_RUST below; when the same
# (repo, version) appears in multiple benchmarks the later one wins.
#
# Originally everything was a single flat dict and we got "lucky" that no
# two benchmarks ever used the same instance number for the same repo. The
# split below makes that organization explicit and keeps overlapping-repo
# instances from clobbering each other silently. Add new benchmarks by
# defining a new dict here and including it in the _merge call.


def _merge_benchmark_specs(*benchmark_dicts: dict[str, dict]) -> dict[str, dict]:
    """Flatten per-benchmark spec dicts into a single repo -> {version: spec}."""
    merged: dict[str, dict] = {}
    for bm in benchmark_dicts:
        for repo, specs in bm.items():
            merged.setdefault(repo, {}).update(specs)
    return merged


# rscore-swe-bench: the original seven rust repos that this fork inherited
# pull-number-keyed specs for. (Some of these PR numbers also happen to
# appear in upstream multilingual / multi-swe-bench corpora; the per-repo
# merge below handles disambiguation.)
RSCORE_SWE_BENCH_SPECS: dict[str, dict] = {
    "burntsushi/ripgrep": SPECS_RIPGREP,
    "sharkdp/bat": SPECS_BAT,
    "astral-sh/ruff": SPECS_RUFF,
    "tokio-rs/tokio": TOKIO_SPECS,
    "uutils/coreutils": COREUTILS_SPECS,
    "nushell/nushell": NUSHELL_SPECS,
    "tokio-rs/axum": AXUM_SPECS,
}

# SWE-bench Multilingual: contributes the semver-keyed tokio specs (e.g.
# "1.40", "1.41", ...). The nushell + coreutils multilingual instances
# (PRs 13246/12950/12901/13831/13605 and 6377/6682/6690/6731/6575) live in
# NUSHELL_SPECS / COREUTILS_SPECS above and are inherited via the rscore
# dict — their PR-number keys never collide with other benchmarks.
SWE_BENCH_MULTILINGUAL_SPECS: dict[str, dict] = {
    "tokio-rs/tokio": SPECS_TOKIO_MULTILINGUAL,
}

# Multi-SWE-Bench (ByteDance-Seed). The 14 rust instances we use are all
# nushell PRs — those PR numbers are nushell-specific and don't overlap
# with the multilingual nushell PRs above, so they live in NUSHELL_SPECS.
# This dict is empty for now but exists so it's obvious where Multi-SB
# additions go.
MULTI_SWE_BENCH_SPECS: dict[str, dict] = {}

# SWE-bench Plus-Plus (TuringEnterprises). The three rust instances we run.
SWE_BENCH_PLUS_PLUS_SPECS: dict[str, dict] = {
    "aptos-labs/aptos-core": SPECS_APTOS,            # 16152
    "unicode-org/icu4x": SPECS_ICU4X,                # 6776
    "uutils/coreutils": SPECS_COREUTILS_PLUS_PLUS,   # 8478
}

# Rust-SWE-Bench (user2f86/rustbench). Covers the 38 selected instances
# across tokio-rs/axum (19), async-graphql/async-graphql (14),
# nushell/nushell (5) plus the 23 other rustbench repos that only need the
# generic fallback for env-image build to work. Per-repo specs:
#
# * tokio-rs/axum: pull-number entries are inherited from AXUM_SPECS via
#   the rscore dict; we add a None fallback so versions not pinned there
#   (rust-sb's "0.6", "0.7", "1.0", etc.) fall back to the generic.
# * async-graphql/async-graphql: 14 rust-sb instances, all generic.
# * nushell/nushell: PR 10405 has hand-tuned entry in NUSHELL_SPECS;
#   the other rust-sb PRs (10395, 11169, 13357) and PR 12901 fall back to
#   the None entry of NUSHELL_SPECS.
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
    # Pull in AXUM_SPECS so the 2 rust-sb axum instances whose PR numbers
    # match (682, 1934) get the hand-tuned specs via instance_suffix
    # lookup. The remaining 17 axum instances need a None fallback that
    # avoids `--workspace --all-targets`: axum's workspace contains
    # examples like `rest-grpc-multiplex` that depend on `protoc` which
    # isn't in the rust base image. Restrict to `-p axum` (lib + bins +
    # tests of just the axum crate) so we don't pull example deps.
    "tokio-rs/axum": {
        **AXUM_SPECS,
        None: {
            "docker_specs": {"rust_version": "1.88"},
            # --all-features pulls in optional dev-deps like `headers`
            # that older axum versions only declare under feature gates
            # (axum-529 v0.3 fails without it: "unresolved import `headers`").
            "install": ["cargo test -p axum --all-features --no-run --no-fail-fast"],
            "test_cmd": ["cargo test -p axum --all-features --no-fail-fast"],
        },
    },
    "async-graphql/async-graphql": SPECS_ASYNC_GRAPHQL,
    "nushell/nushell": NUSHELL_SPECS,
})

# Benchmark-keyed mapping: benchmark_name -> repo -> {version_or_None: spec}.
# Use this when an instance carries a "benchmark" field so the lookup respects
# the benchmark-repo-version hierarchy instead of the flattened repo-version view.
MAP_BENCHMARK_REPO_VERSION_TO_SPECS_RUST: dict[str, dict[str, dict]] = {
    "rscore-swe-bench": RSCORE_SWE_BENCH_SPECS,
    "swe-bench-multilingual": SWE_BENCH_MULTILINGUAL_SPECS,
    "multi-swe-bench": MULTI_SWE_BENCH_SPECS,
    "swe-bench-plus-plus": SWE_BENCH_PLUS_PLUS_SPECS,
    "rust-swe-bench": RUST_SWE_BENCH_SPECS,
}

# Aggregate mapping (the harness-facing flat dict). Built by merging the
# per-benchmark dicts in chronological order: later benchmarks override
# earlier ones if there's a (repo, version) collision.
MAP_REPO_VERSION_TO_SPECS_RUST = _merge_benchmark_specs(
    RSCORE_SWE_BENCH_SPECS,
    SWE_BENCH_MULTILINGUAL_SPECS,
    MULTI_SWE_BENCH_SPECS,
    SWE_BENCH_PLUS_PLUS_SPECS,
    RUST_SWE_BENCH_SPECS,
)

# Constants - Repository Specific Installation Instructions
MAP_REPO_TO_INSTALL_RUST = {}
