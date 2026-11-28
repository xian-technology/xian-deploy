"""Release-image probes through the deployment role and its actual manifest inputs."""

import hashlib
import importlib.util
import json
import os
import unittest
from unittest.mock import patch

from ansible_harness import (
    REPO_ROOT,
    PlaybookTestCase,
    canonical_profile,
    requires_ansible,
    run_play,
)

COMMIT = "0880b4d378f347ab16e54ec677ff50d803f37d62"
DIGEST = "cd1b4d4fc38d108ad57e557cb9d15a0cdce044c2c2c21324166dee39e2cc8d00"
TIMER = "cometbft_abci_flush_patch_sha256"
STOCK = "0.39.0+" + COMMIT
PATCHED = STOCK + ".xian." + DIGEST
UPSTREAM = {
    "cometbft_version": "0.40.0",
    "cometbft_source_url": "https://codeload.github.com/cometbft/cometbft/tar.gz/"
    + COMMIT,
    "cometbft_source_commit": COMMIT,
    "cometbft_source_sha256": "c421c1461494d4e1e922a334f1899aab2f638e990a465316ed6e2437a8d71a66",
}
TAG = {
    "cometbft_version": "0.39.3",
    "cometbft_source_url": "https://github.com/cometbft/cometbft/archive/refs/tags/v0.39.3.tar.gz",
    "cometbft_source_sha256": "f674a39ce3bdb3f62ac547a1c3296142ef1433f56fff185055c50a38b3afeee8",
}


def release(build):
    return {"schema_version": 1, "build": build}


class ReleasePins(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = REPO_ROOT / "roles/xian_profile/filter_plugins/comet_release.py"
        spec = importlib.util.spec_from_file_location("comet_release", path)
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)

    def test_matches_stock_and_patch_only_under_declared_inputs(self):
        for build, correct in [
            (TAG, "0.39.0"),
            (UPSTREAM, STOCK),
            ({**UPSTREAM, TIMER: DIGEST}, PATCHED),
        ]:
            with self.subTest(build=build):
                pattern = self.module.version_pattern(release(build))
                self.assertRegex(correct, pattern)
                for wrong in {
                    "0.39.0",
                    STOCK,
                    PATCHED,
                    PATCHED + "x",
                    STOCK + "\nother",
                } - {correct}:
                    self.assertNotRegex(wrong, pattern)

    def test_rejects_illegal_pins(self):
        for override in [
            {TIMER: None},
            {TIMER: DIGEST.upper()},
            {"cometbft_source_url": "https://invalid"},
            {"cometbft_source_sha256": "e" * 64},
            {"cometbft_version": "0.39.3"},
            {"cometbft_source_commit": "A" * 40},
            {"cometbft_patch_path": "retired"},
            {"cometbft_history_revision": "deprecated"},
        ]:
            with self.subTest(override=override), self.assertRaises(ValueError):
                self.module.version_pattern(
                    release({**UPSTREAM, TIMER: DIGEST, **override})
                )

    def test_old_or_unknown_stock_sources_have_bounded_version_checks(self):
        other_commit = "a" * 40
        pat = self.module.version_pattern(
            release({**UPSTREAM, "cometbft_source_commit": other_commit})
        )
        self.assertRegex("0.40.1+" + other_commit, pat)
        self.assertNotRegex(STOCK, pat)
        self.assertNotRegex("0.40.1+" + other_commit + ".xian.bad", pat)
        pat = self.module.version_pattern(
            release({**TAG, "cometbft_version": "0.39.2"})
        )
        self.assertRegex("0.39.0", pat)
        self.assertNotRegex(PATCHED, pat)
        self.assertEqual(self.module.version_pattern(None), "")

    def test_invalid_stock_shape_or_retired_patch_is_rejected(self):
        for manifest in [
            False,
            {},
            {"schema_version": True, "build": UPSTREAM},
            {"schema_version": 2, "build": UPSTREAM},
            release([]),
            release({**TAG, "cometbft_source_url": ""}),
            release({**TAG, "cometbft_source_sha256": "invalid"}),
            release({**TAG, "cometbft_patch_sha256": DIGEST}),
        ]:
            with self.subTest(manifest=manifest), self.assertRaises(ValueError):
                self.module.version_pattern(manifest)


@requires_ansible
class ReleaseProbe(PlaybookTestCase):
    def check(
        self, build, observed, *, mode="image", profile_build=None, trusted=False
    ):
        docker = self.workdir / "docker"
        commands = self.workdir / "calls"
        commands.write_text("")
        docker.write_text("""#!/usr/bin/env python3
import json,os,sys
a = sys.argv[1:]
with open(os.environ['PROBE_CALLS'], 'a') as stream: print(json.dumps(a), file=stream)
if a[0] == 'compose' and 'ps' in a: print('installed-container')
elif a[:3] == ['inspect','--format','{{.Image}}']: print('sha256:' + 'a'*64)
elif a[-1:] == ['version']: print(os.environ['PROBE_BINARY'])
else: raise SystemExit(1)
""")
        docker.chmod(0o755)
        profile = canonical_profile()
        if profile_build is not None:
            profile["node_release_manifest"] = release(profile_build)
        network = {
            "chain_id": "local",
            "genesis_sha256": "a" * 64,
            "node_release_manifest": release(build),
        }
        variables = {
            "xian_comet_probe_mode": mode,
            "xian_project_name": "xian-test",
            "xian_deploy_root": str(self.workdir / "deploy"),
        }
        if trusted:
            variables["xian_trusted_release"] = {
                "network_manifest_sha256": hashlib.sha256(
                    json.dumps(network).encode()
                ).hexdigest(),
                "node_image": profile["node_integrated_image"],
            }
        with patch.dict(
            os.environ,
            {
                "PATH": str(self.workdir) + os.pathsep + os.environ["PATH"],
                "PROBE_CALLS": str(commands),
                "PROBE_BINARY": observed,
            },
        ):
            result = run_play(
                self.workdir,
                profile=profile,
                manifest=network,
                variables=variables,
                tasks=[
                    {
                        "ansible.builtin.include_role": {
                            "name": "xian_runtime",
                            "tasks_from": "check_comet_release",
                        }
                    }
                ],
            )
        return result, [json.loads(line) for line in commands.read_text().splitlines()]

    def test_network_requires_the_timer_image_before_an_applied_action(self):
        result, calls = self.check({**UPSTREAM, TIMER: DIGEST}, STOCK)
        self.assertPlayFailed(result, "CometBFT binary version")
        self.assertEqual(
            calls[0][:6],
            ["run", "--rm", "--network", "none", "--entrypoint", "cometbft"],
        )
        self.assertPlaySucceeded(self.check({**UPSTREAM, TIMER: DIGEST}, PATCHED)[0])

    def test_profile_cannot_silently_downgrade_an_explicit_network_patch(self):
        result, calls = self.check(
            {**UPSTREAM, TIMER: DIGEST}, STOCK, profile_build=UPSTREAM, trusted=True
        )
        self.assertPlayFailed(result, "profile and network")
        self.assertEqual(calls, [])
        self.assertPlaySucceeded(
            self.check({**UPSTREAM, TIMER: DIGEST}, STOCK, profile_build=UPSTREAM)[0]
        )

    def test_restart_uses_immutable_installed_image_and_health_uses_live_binary(self):
        result, calls = self.check(TAG, "0.39.0", mode="installed")
        self.assertPlaySucceeded(result)
        self.assertIn("sha256:" + "a" * 64, calls[-1])
        result, calls = self.check(UPSTREAM, PATCHED, mode="running")
        self.assertPlayFailed(result, "CometBFT binary version")
        self.assertEqual(calls[-1][-5:], ["exec", "-T", "abci", "cometbft", "version"])
