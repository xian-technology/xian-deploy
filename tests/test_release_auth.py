"""Offline publication and verification with real SLH-DSA signatures."""

import copy
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path

FILES = Path(__file__).absolute().parents[1] / "roles/xian_malachite/files"
TOOL = FILES / "release_auth.py"
IMAGE = "registry.invalid/xian-node@sha256:" + "a" * 64
ROLES = ("root", "targets", "snapshot", "timestamp", "releases", "checkpoints")


def command(*args, check=True):
    result = subprocess.run(
        [sys.executable, TOOL, *args], capture_output=True, text=True
    )
    if check and result.returncode:
        raise AssertionError(result.stderr)
    return result


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Ceremony:
    def __init__(self, path, *, manifest=None):
        self.home = Path(path)
        self.repo = self.home / "repo"
        self.repo.mkdir()
        self.manifest = self.home / "release-manifest.json"
        self.manifest.write_bytes(manifest or b'{"consensus":{"engine":"malachite"}}\n')
        self.expiry = str(int(time.time()) + 86400)
        self.keys = {}
        self.policy = self.home / "policy.json"
        self.pins = {}
        for role in ROLES:
            self.rotate(role)
        self.bootstrap = self.publish("root")
        self.publish("targets")
        self.publish("releases")
        self.refresh()

    def rotate(self, role):
        count = 1 if role in ("snapshot", "timestamp") else 5
        paths = [self.home / f"{role}-{time.time_ns()}-{i}" for i in range(count)]
        self.keys[role] = paths
        self.pins[role] = [
            command("keygen", "--key", key).stdout.strip() for key in paths
        ]
        self.policy.write_text(json.dumps(self.pins))

    def publish(
        self, role, version=1, keys=None, includes=(), expires=None, checkpoint=None
    ):
        stage = Path(tempfile.mkdtemp(dir=self.home))
        draft = stage / "draft.json"
        args = [
            "prepare",
            "--role",
            role,
            "--policy",
            self.policy,
            "--version",
            str(version),
            "--expires",
            expires or self.expiry,
            "--out",
            draft,
        ]
        if checkpoint:
            args += ["--checkpoint", checkpoint]
        if role.startswith("releases") and role not in self.pins.get("children", {}):
            args += ["--manifest", self.manifest, "--image", IMAGE, "--sequence", "9"]
        for dep in includes:
            args += ["--include", self.repo / dep]
        command(*args)
        for key in self.keys[role][:3] if keys is None else keys:
            command("sign", "--metadata", draft, "--key", key, "--signatures", stage)
        return Path(
            command(
                "publish",
                "--metadata",
                draft,
                "--signatures",
                stage,
                "--repository",
                self.repo,
            ).stdout.strip()
        )

    def refresh(self, version=1, targets=1, release=1):
        self.publish(
            "snapshot",
            version,
            includes=[f"{targets}.targets.json", f"{release}.releases.json"],
        )
        self.publish("timestamp", version, includes=[f"{version}.snapshot.json"])

    def arguments(self):
        return [
            "--image",
            IMAGE,
            "--manifest",
            self.manifest,
            "--manifest-sha256",
            digest(self.manifest),
            "--sequence",
            "9",
            "--expires",
            self.expiry,
            "--root",
            self.bootstrap,
            "--root-sha256",
            digest(self.bootstrap),
            "--repository",
            self.repo,
            "--state",
            self.home / "approved.db",
        ]


class RotationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.c = Ceremony(temp.name)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.repo = shutil.copytree(self.c.repo, self.work / "repo")
        self.args = self.c.arguments()
        self.args[self.args.index("--repository") + 1] = self.repo
        self.args[-1] = self.work / "state.db"

    def test_signed_metadata_matches_exact_manifest_and_image(self):
        command("verify", *self.args)
        command("verify", *self.args)
        for arg, value in [
            ("--image", IMAGE[:-1] + "b"),
            ("--sequence", "10"),
            ("--expires", "4102444800"),
            ("--root-sha256", "c" * 64),
            ("--manifest-sha256", "f" * 64),
        ]:
            changed = self.args.copy()
            changed[changed.index(arg) + 1] = value
            self.assertNotEqual(
                command("verify", *changed, check=False).returncode, 0, arg
            )

    def test_threshold_and_metadata_integrity(self):
        for name in (
            "timestamp.json",
            "1.snapshot.json",
            "1.targets.json",
            "1.releases.json",
        ):
            path = self.repo / name
            raw = path.read_bytes()
            obj = json.loads(raw)
            obj["signatures"].pop()
            path.write_text(json.dumps(obj))
            self.assertNotEqual(
                command("verify", *self.args, check=False).returncode, 0, name
            )
            path.write_bytes(raw)

    def clone_ceremony(self):
        c = copy.deepcopy(self.c)
        c.repo = self.repo
        c.home = self.work
        c.policy = self.work / "policy.json"
        c.policy.write_text(json.dumps(c.pins))
        return c

    def reject(self):
        result = command("verify", *self.args, check=False)
        self.assertNotEqual(result.returncode, 0)
        return result.stderr

    def test_fresh_online_metadata_cannot_bless_a_bad_delegated_signature(self):
        ceremony = self.clone_ceremony()
        release = self.repo / "1.releases.json"
        doc = json.loads(release.read_bytes())
        signature = doc["signatures"][0]
        signature["sig"] = "0" * len(signature["sig"])
        release.write_text(json.dumps(doc))
        ceremony.refresh(version=2)
        self.assertIn("2/3", self.reject())

    def test_root_requires_both_quorums_and_no_skips(self):
        c = self.clone_ceremony()
        old = c.keys["root"]
        c.rotate("root")
        for keys in [old[:3], c.keys["root"][:3], old[:3] + c.keys["root"][:3]]:
            path = c.publish("root", 2, keys)
            if len(keys) == 3:
                self.reject()
                path.unlink()
        command("verify", *self.args)
        c.publish("root", 3, old[:3])
        self.reject()
        (self.repo / "3.root.json").rename(self.repo / "4.root.json")
        self.reject()

    def test_revocation_survives_failed_child_and_restart(self):
        c = self.clone_ceremony()
        command("verify", *self.args)
        c.rotate("targets")
        c.publish("root", 2)
        self.reject()
        # Withholding the new root must never restore the old targets key.
        (self.repo / "2.root.json").unlink()
        self.reject()
        c.publish("targets", 2)
        c.refresh(2, targets=2)
        command("verify", *self.args)
        shutil.copyfile(self.c.repo / "timestamp.json", self.repo / "timestamp.json")
        self.reject()

    def test_delegation_rotation_and_role_substitution(self):
        c = self.clone_ceremony()
        c.rotate("releases")
        c.publish("targets", 2)
        c.refresh(2, targets=2)
        self.reject()
        c.publish("releases", 2, keys=c.keys["checkpoints"][:3])
        c.refresh(3, targets=2, release=2)
        self.reject()
        c.publish("releases", 3)
        c.refresh(4, targets=2, release=3)
        command("verify", *self.args)

    def test_rejects_reused_role_keys(self):
        c = self.clone_ceremony()
        c.pins["targets"][0] = c.pins["root"][0]
        c.policy.write_text(json.dumps(c.pins))
        with self.assertRaisesRegex(AssertionError, "distinct"):
            c.publish("root", 2)

    def test_signing_rejects_other_algorithms_and_public_files(self):
        c = self.clone_ceremony()
        key = self.work / "weak"
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ED25519", "-out", key], check=True
        )
        key.chmod(0o600)
        with self.assertRaisesRegex(AssertionError, "expected SLH-DSA"):
            c.publish("releases", 2, keys=[key])
        key.chmod(0o644)
        with self.assertRaisesRegex(AssertionError, "private"):
            c.publish("releases", 2, keys=[key])
        self.assertNotEqual(command("keygen", "--key", key, check=False).returncode, 0)

    def test_expired_timestamp_and_mixed_snapshot(self):
        c = self.clone_ceremony()
        c.publish(
            "timestamp",
            2,
            includes=["1.snapshot.json"],
            expires=str(int(time.time()) + 5),
        )
        time.sleep(5)
        self.reject()
        c.publish("timestamp", 3, includes=["1.snapshot.json"])
        command("verify", *self.args)
        c.publish("snapshot", 2, includes=["1.targets.json", "1.releases.json"])
        shutil.copyfile(self.repo / "2.snapshot.json", self.repo / "1.snapshot.json")
        self.reject()

    def test_scoped_nested_release_and_independent_checkpoint(self):
        c = self.clone_ceremony()
        c.pins["children"] = {"releases": {"releases-native": "releases/malachite/*"}}
        c.rotate("releases-native")
        c.publish("releases", 2)
        c.publish("releases-native")
        checkpoint = self.work / "checkpoint.json"
        checkpoint.write_bytes(b'{"height":123,"chain_id":"local"}')
        c.publish("checkpoints", checkpoint=checkpoint)
        c.publish(
            "snapshot",
            2,
            includes=[
                "1.targets.json",
                "2.releases.json",
                "1.releases-native.json",
                "1.checkpoints.json",
            ],
        )
        c.publish("timestamp", 2, includes=["2.snapshot.json"])
        command("verify", *self.args)
        args = [
            "verify-checkpoint",
            "--checkpoint",
            checkpoint,
            *self.args[self.args.index("--root") :],
        ]
        command(*args)
        checkpoint.write_bytes(b"{}")
        self.assertNotEqual(command(*args, check=False).returncode, 0)

    def test_online_key_rotation_and_freshness(self):
        c = self.clone_ceremony()
        command("verify", *self.args)
        c.rotate("timestamp")
        c.rotate("snapshot")
        c.publish("root", 2)
        self.reject()
        c.refresh(2)
        command("verify", *self.args)

    def test_release_sequence_floor_survives_migration(self):
        import sqlite3

        with closing(sqlite3.connect(self.args[-1])) as db, db:
            db.execute(
                "CREATE TABLE approvals(version INTEGER PRIMARY KEY,digest TEXT NOT NULL)"
            )
            db.execute("INSERT INTO approvals VALUES (10,'newer')")
        self.assertIn("release rollback", self.reject())
