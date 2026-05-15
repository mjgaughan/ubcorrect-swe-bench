"""Tests for the per-instance axum spec factory + resolve_spec.

These guard against regressing the de-hardcoding work that replaced
the per-PR AXUM_SPECS table with a single callable factory.
"""
import unittest

from swebench.harness.constants.rust import (
    AXUM_SPECS,
    FIXTURES_DIR,
    _axum_spec_factory,
    _find_cargo_lock_fixture,
    resolve_spec,
)


class TestAxumSpecFactory(unittest.TestCase):
    def test_axum_specs_is_just_a_none_keyed_callable(self):
        """Was a 7-entry per-PR table; now there are no PR keys at all."""
        self.assertEqual(list(AXUM_SPECS.keys()), [None])
        self.assertTrue(callable(AXUM_SPECS[None]))

    def test_factory_with_fixture(self):
        """An instance whose instance_id matches an existing fixture
        file should get pre_install + --locked. axum-1934's fixture
        ships in repo, so this is the canonical positive case."""
        spec = _axum_spec_factory({"instance_id": "tokio-rs__axum-1934"})
        self.assertEqual(spec["docker_specs"], {"rust_version": "1.83"})
        self.assertIn("pre_install", spec)
        # pre_install should drop a Cargo.lock from the fixture.
        self.assertTrue(any("Cargo.lock" in cmd for cmd in spec["pre_install"]))
        # --locked appears in both install and test_cmd.
        self.assertIn("--locked", spec["install"][0])
        self.assertIn("--locked", spec["test_cmd"][0])
        # The scope is still --package axum --lib (workspace package
        # name == repo name; lib scope is the universal default for axum).
        self.assertIn("--package axum --lib", spec["install"][0])
        self.assertIn("--package axum --lib", spec["test_cmd"][0])
        # PR-specific libtest filters are gone; strict-tests handles
        # that downstream by reading F2P/P2P off the instance.
        self.assertNotIn("routing::tests", spec["test_cmd"][0])
        self.assertNotIn("trailing", spec["test_cmd"][0])

    def test_factory_without_fixture(self):
        """An axum PR without a Cargo.lock fixture (most of the rust-sb
        axum cohort) still gets a spec; no pre_install, no --locked.
        Choosing a synthetic instance_id that's guaranteed to not have
        a fixture committed."""
        instance_id = "tokio-rs__axum-99999999"
        self.assertIsNone(
            _find_cargo_lock_fixture(instance_id),
            "test premise: no fixture for the synthetic id",
        )
        spec = _axum_spec_factory({"instance_id": instance_id})
        self.assertNotIn("pre_install", spec)
        self.assertNotIn("--locked", spec["install"][0])
        self.assertNotIn("--locked", spec["test_cmd"][0])
        self.assertIn("--package axum --lib", spec["test_cmd"][0])

    def test_factory_silences_warnings(self):
        spec = _axum_spec_factory({"instance_id": "tokio-rs__axum-1934"})
        self.assertTrue(spec["test_cmd"][0].startswith("RUSTFLAGS=-Awarnings"))

    def test_factory_test_cmd_passes_no_fail_fast(self):
        spec = _axum_spec_factory({"instance_id": "tokio-rs__axum-1934"})
        self.assertIn("--no-fail-fast", spec["test_cmd"][0])

    def test_factory_handles_empty_instance(self):
        """Robustness: should not crash if invoked with no instance
        (e.g. early discovery code) or instance without instance_id."""
        spec_a = _axum_spec_factory(None)
        spec_b = _axum_spec_factory({})
        for spec in (spec_a, spec_b):
            self.assertEqual(spec["docker_specs"], {"rust_version": "1.83"})
            self.assertNotIn("pre_install", spec)


class TestResolveSpec(unittest.TestCase):
    def test_resolve_spec_evaluates_callable_with_axum(self):
        """resolve_spec must dispatch through the callable so callers
        like make_test_spec don't have to know which repos use factories."""
        instance = {"instance_id": "tokio-rs__axum-1934", "version": "0.6"}
        spec = resolve_spec(AXUM_SPECS, instance)
        self.assertIsInstance(spec, dict)
        self.assertIn("test_cmd", spec)
        # different instance, different fixture lookup, but same shape
        spec2 = resolve_spec(AXUM_SPECS, {"instance_id": "tokio-rs__axum-99999999", "version": "0.6"})
        self.assertIsInstance(spec2, dict)
        # one has --locked (fixture exists), the other doesn't
        self.assertNotEqual(spec["test_cmd"][0], spec2["test_cmd"][0])

    def test_resolve_spec_static_dict_unchanged(self):
        """resolve_spec must still work with the old static-dict shape
        so existing per-PR spec dicts (tokio, nushell, etc.) keep
        working without modification."""
        repo_specs = {
            "1.40": {"test_cmd": ["cargo test foo"]},
            "1934": {"test_cmd": ["cargo test bar"]},
            None: {"test_cmd": ["cargo test baz"]},
        }
        # version match wins first
        self.assertEqual(
            resolve_spec(repo_specs, {"version": "1.40", "instance_id": "tokio-rs__tokio-1934"})["test_cmd"],
            ["cargo test foo"],
        )
        # then instance suffix
        self.assertEqual(
            resolve_spec(repo_specs, {"version": "9.99", "instance_id": "x__y-1934"})["test_cmd"],
            ["cargo test bar"],
        )
        # else None fallback
        self.assertEqual(
            resolve_spec(repo_specs, {"version": "9.99", "instance_id": "x__y-77"})["test_cmd"],
            ["cargo test baz"],
        )

    def test_resolve_spec_no_instance(self):
        repo_specs = {None: {"test_cmd": ["x"]}}
        self.assertEqual(resolve_spec(repo_specs, None)["test_cmd"], ["x"])
        self.assertEqual(resolve_spec(repo_specs, {})["test_cmd"], ["x"])

    def test_resolver_dispatches_callable_in_versioned_slot(self):
        """A repo that wants per-version derivation can stick a callable
        at any version key, not just None."""
        called = {"count": 0}

        def factory(inst):
            called["count"] += 1
            return {"test_cmd": [f"cargo test for {inst['instance_id']}"]}

        repo_specs = {"0.6": factory, None: {"test_cmd": ["fallback"]}}
        out = resolve_spec(repo_specs, {"version": "0.6", "instance_id": "x__y-1"})
        self.assertEqual(out["test_cmd"], ["cargo test for x__y-1"])
        self.assertEqual(called["count"], 1)


if __name__ == "__main__":
    unittest.main()
