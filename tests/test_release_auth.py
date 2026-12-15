"""Exercise the actual SLH-DSA provider and the offline release CLI."""

import hashlib
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

TOOL = (
    Path(__file__).absolute().parents[1] / "roles/xian_malachite/files/release_auth.py"
)
IMAGE = "registry.invalid/xian-node@sha256:" + "a" * 64


def command(*args, check=True):
    return subprocess.run(
        [sys.executable, TOOL, *args],
        capture_output=True,
        text=True,
        check=check,
    )


def signed_release(directory):
    root = Path(directory)
    manifest = root / "release-manifest.json"
    manifest.write_text('{"consensus":{"engine":"malachite"}}\n')
    keys = [root / f"offline-{index}" for index in range(5)]
    pins = [command("keygen", "--key", key).stdout.strip() for key in keys]
    trust = root / "pins.json"
    trust.write_text(json.dumps(pins))
    expires = str(int(time.time()) + 3600)
    args = [
        "--manifest",
        manifest,
        "--image",
        IMAGE,
        "--sequence",
        "9",
        "--expires",
        expires,
        "--signatures",
        root,
    ]
    for key in keys[:3]:
        command("sign", "--key", key, *args)
    return args + [
        "--pins",
        trust,
        "--manifest-sha256",
        hashlib.sha256(manifest.read_bytes()).hexdigest(),
    ]


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.args = signed_release(self.root)

    def rejected(self, reason, **changes):
        args = self.args.copy()
        for option, value in changes.items():
            args[args.index("--" + option.replace("_", "-")) + 1] = value
        result = command("verify", *args, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(reason, result.stderr)

    def test_exact_release_requires_independent_signatures(self):
        command("verify", *self.args)
        self.rejected("threshold", image=IMAGE[:-1] + "b")
        self.rejected("threshold", sequence="8")
        self.rejected("threshold", expires="4102444800")
        self.rejected("expired", expires="1")
        self.rejected("digest", manifest_sha256="b" * 64)
        manifest = self.root / "release-manifest.json"
        manifest.write_bytes(manifest.read_bytes() + b" ")
        self.rejected(
            "threshold",
            manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest(),
        )

    def test_persistent_floor_rejects_an_older_valid_approval_and_equivocation(self):
        state = self.root / "approvals.sqlite"
        command("verify", *self.args, "--state", state)
        command("verify", *self.args, "--state", state)
        for version in ("8", "9", "10"):
            signatures = self.root / version
            signatures.mkdir()
            args = self.args.copy()
            args[args.index("--sequence") + 1] = version
            args[args.index("--expires") + 1] = "4102444800"
            args[args.index("--signatures") + 1] = signatures
            for index in range(3):
                command("sign", "--key", self.root / f"offline-{index}", *args[:-4])
            result = command("verify", *args, "--state", state, check=False)
            if version == "10":
                self.assertEqual(result.returncode, 0, result.stderr)
            else:
                self.assertIn("rollback", result.stderr)

    def test_duplicate_keys_copied_signatures_and_unsafe_secrets(self):
        first, second, _ = sorted(self.root.glob("*.sig"))
        first.write_bytes(second.read_bytes())
        self.rejected("threshold")
        first.unlink()
        self.rejected("threshold")
        pins = self.root / "pins.json"
        pins.write_text(json.dumps([json.loads(pins.read_text())[0]] * 5))
        self.rejected("distinct")
        key = self.root / "offline-0"
        self.assertEqual(key.stat().st_mode & 0o777, 0o600)
        self.assertNotEqual(command("keygen", "--key", key, check=False).returncode, 0)
        weaker = self.root / "other-algorithm.pem"
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ED25519", "-out", weaker], check=True
        )
        weaker.chmod(0o600)
        result = command("sign", "--key", weaker, *self.args[:-4], check=False)
        self.assertIn("expected SLH-DSA-SHA2-192s", result.stderr)
        key.chmod(0o644)
        result = command("sign", "--key", key, *self.args[:-4], check=False)
        self.assertIn("private", result.stderr)
