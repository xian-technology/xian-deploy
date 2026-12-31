"""Exercise the native validator image with a real Compose render and home."""

import hashlib
import json
import shutil
import sys
from pathlib import Path

from ansible_harness import REPO_ROOT, PlaybookTestCase, load_yaml, requires_ansible, run_play

ROLE = REPO_ROOT / "roles/xian_malachite"
sys.path.insert(0, str(ROLE / "files"))
from read_prepared_home import read_home
from check_profile import check_profile


class NativeHomeTests(PlaybookTestCase):
    def setUp(self):
        super().setUp()
        home = self.workdir
        self.genesis = home / "genesis.json"
        self.genesis.write_bytes(b'{"chain_id":"qualification"}')
        self.pin = hashlib.sha256(self.genesis.read_bytes()).hexdigest()
        self.seed = home / "app/replay-seed"
        self.config = home / "app/config/genesis.json"
        self.config.parent.mkdir(parents=True)
        self.config.write_bytes(self.genesis.read_bytes())
        self.seed.write_text(self.pin)
        self.data = home / "app/xian/lmdb/data.mdb"
        self.data.parent.mkdir(parents=True)
        self.data.write_bytes(b"fixture")
        (home / "node.json").write_text(json.dumps({"genesis_path": "genesis.json"}))

    def test_native_home_includes_source_pin_and_private_database(self):
        self.assertEqual(read_home(self.workdir, "native")["genesis_sha256"], self.pin)
        for file in (self.genesis, self.seed, self.config):
            with self.subTest(file=file):
                original = file.read_bytes()
                file.write_bytes(original + b"\n")
                with self.assertRaises(ValueError):
                    read_home(self.workdir, "native")
                file.write_bytes(original)
        (self.workdir / "extra").hardlink_to(self.data)
        with self.assertRaises(ValueError):
            read_home(self.workdir, "native")
        self.data.unlink()
        with self.assertRaises(ValueError):
            read_home(self.workdir, "native")

    def test_only_preflight_may_run_before_initialization(self):
        shutil.rmtree(self.workdir / "app")
        result = read_home(self.workdir, "native", "verify")
        self.assertEqual(result["genesis_sha256"], self.pin)
        self.assertFalse((self.workdir / "app").exists())
        with self.assertRaises(FileNotFoundError):
            read_home(self.workdir, "native", "deploy")
        with self.assertRaises(ValueError):
            read_home(self.workdir, "unknown")

    def test_native_profile_requires_consensus_metrics_and_correct_signer(self):
        config = {"metrics_addr": "10.0.0.2:26660"}

        def check(profile):
            check_profile(self.workdir, config, profile, "10.0.0.2", "-", "native")

        check("rpc")
        check("archive")
        with self.assertRaises(ValueError):
            check("indexer")
        with self.assertRaises(ValueError):
            check("validator")
        config["remote_signer"] = {"socket": "signer.sock"}
        check("validator")
        del config["remote_signer"]
        config["validator_key"] = "validator.key"
        check("validator")
        (self.config.parent / "xian.toml").write_text("bds_enabled=true")
        with self.assertRaises(ValueError):
            check("validator")
        (self.config.parent / "xian.toml").unlink()
        del config["metrics_addr"]
        with self.assertRaises(ValueError):
            check("validator")

    def test_store_paths_must_be_direct_in_both_runtimes(self):
        lock = self.data.with_name("lock.mdb")
        lock.touch()
        for runtime in ("integrated", "native"):
            paths = [self.data, lock, self.data.parent]
            if runtime == "native":
                paths.extend([self.genesis, self.seed])
            for file in paths:
                with self.subTest(file=file, runtime=runtime):
                    target = file.rename(self.workdir / "linked")
                    file.symlink_to(target)
                    try:
                        with self.assertRaisesRegex(ValueError, "symlink"):
                            read_home(self.workdir, runtime)
                    finally:
                        file.unlink()
                        target.rename(file)
            self.assertEqual(read_home(self.workdir, runtime)["genesis_sha256"], self.pin)


@requires_ansible
class NativeComposeTests(PlaybookTestCase):
    def test_render_read_only_native_validator(self):
        rendered = self.workdir / "docker-compose.yml"
        variables = {
            "xian_malachite_runtime": "native",
            "xian_malachite_home": "/srv/node",
            "xian_malachite_image": "registry.invalid/validator@sha256:" + "1" * 64,
            "xian_malachite_config_sha256": "2" * 64,
            "xian_malachite_profile": "validator",
        }
        options = {"src": str(ROLE / "templates/docker-compose.yml.j2"), "dest": str(rendered)}
        self.assertPlaySucceeded(run_play(
            self.workdir, variables=variables, tasks=[{"ansible.builtin.template": options}],
        ))
        services = load_yaml(rendered)["services"]
        self.assertEqual(list(services), ["node"])
        node = services["node"]
        self.assertTrue(node["read_only"])
        self.assertEqual(node["user"], "10001:10001")
        self.assertEqual(
            node["labels"], {"io.xian.config-sha256": "2" * 64, "io.xian.profile": "validator"}
        )
        self.assertNotIn("environment", node)
        self.assertEqual(node["volumes"][0]["target"], "/var/lib/xian/malachite")


@requires_ansible
class NativeManifestTests(PlaybookTestCase):
    def test_selects_runtime_in_the_approved_manifest(self):
        from types import SimpleNamespace
        from release_metadata import release_info

        path = self.workdir / "recipe"
        args = SimpleNamespace(
            manifest=path, image="node@sha256:" + "1" * 64, expires=1, sequence=1, runtime="native"
        )
        manifest = {"consensus": {"engine": "malachite"}}
        path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "runtime"):
            release_info(args)
        manifest.update(runtime="native", schema_version=1, images={"validator": "xian-validator"})
        path.write_text(json.dumps(manifest))
        release_info(args)
        args.runtime = "integrated"
        with self.assertRaisesRegex(ValueError, "runtime"):
            release_info(args)
        args.runtime = "native"
        for field, value in (("schema_version", 2), ("schema_version", True), ("images", {})):
            path.write_text(json.dumps({**manifest, field: value}))
            with self.assertRaisesRegex(ValueError, "manifest"):
                release_info(args)
