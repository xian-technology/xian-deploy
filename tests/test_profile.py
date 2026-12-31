"""Profile preflight is independent of Docker and release acquisition."""

import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).absolute().parents[1] / "roles/xian_malachite/files"))
from check_profile import check_profile
from indexer_credentials import prepare_credentials, verify_credentials


class ProfileTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "app/config/xian.toml"
        self.path.parent.mkdir(parents=True)
        self.toml = 'metrics_enabled=true\nmetrics_host="10.0.0.1"\n'
        self.config = {"metrics_addr": "10.0.0.1:26660"}

    def check(self, profile):
        self.path.write_text(self.toml)
        pin = hashlib.sha256(self.path.read_bytes()).hexdigest()
        check_profile(self.root, self.config, profile, "10.0.0.1", pin)

    def test_replica_profiles_and_remote_signer(self):
        self.check("archive")
        self.check("rpc")
        self.config["remote_signer"] = {"socket": "signer.sock"}
        self.check("validator")
        with self.assertRaises(ValueError):
            self.check("rpc")
        self.config["validator_key"] = "validator.key"
        with self.assertRaises(ValueError):
            self.check("validator")

    def test_replica_rejects_stray_key_and_public_metrics(self):
        self.toml = self.toml.replace("10.0.0.1", "0.0.0.0")
        with self.assertRaises(ValueError):
            self.check("rpc")
        self.toml = self.toml.replace("0.0.0.0", "10.0.0.1")
        (self.root / "validator.key").touch()
        with self.assertRaises(ValueError):
            self.check("archive")

    def test_indexer_refuses_redirects_and_database_on_other_profiles(self):
        self.toml += (
            'bds_enabled=true\n[bds]\nport=55432\n'
            'password_file="/run/secrets/xian_bds"\nrpc_url="http://127.0.0.1:26657"\n'
        )
        self.check("indexer")
        with self.assertRaises(ValueError):
            self.check("rpc")
        base = self.toml
        for override in ('dsn="postgres://other"', 'host="other"', 'catchup_enabled=false', 'user="postgres"'):
            self.toml = base + override
            with self.assertRaises(ValueError):
                self.check("indexer")

    def test_private_secret_directory_is_reused_and_partial_loss_is_rejected(self):
        target = self.root / "credentials"
        self.assertTrue(prepare_credentials(target))
        self.assertEqual(target.stat().st_mode & 0o777, 0o700)
        secrets = {p.name: p.read_bytes() for p in target.iterdir()}
        self.assertEqual(len(set(secrets.values())), 3)
        self.assertFalse(prepare_credentials(target))
        self.assertEqual({p.name: p.read_bytes() for p in target.iterdir()}, secrets)
        (target / "xian_bds").unlink()
        with self.assertRaises(ValueError):
            prepare_credentials(target)

    def test_only_rpc_and_indexer_replicas_can_select_replica_pruning(self):
        self.config["retention"] = {"profile": "replica", "keep_blocks": 100, "archive_confirmed": True}
        self.check("rpc")
        with self.assertRaises(ValueError):
            self.check("archive")
        self.config["validator_key"] = "validator.key"
        with self.assertRaises(ValueError):
            self.check("validator")
        self.config["retention"]["profile"] = "validator"
        self.check("validator")

    def test_metrics_and_digest_require_exact_matches(self):
        self.check("rpc")
        with self.assertRaises(ValueError):
            check_profile(self.root, self.config, "rpc", "10.0.0.1", "f" * 64)
        self.toml += "metrics_port=9109\n"
        with self.assertRaises(ValueError):
            self.check("rpc")
        self.toml = 'metrics_host="10.0.0.1"\n'
        with self.assertRaises(ValueError):
            self.check("rpc")
        self.toml += "metrics_enabled=true\n"
        self.config.clear()
        with self.assertRaises(ValueError):
            self.check("rpc")

    def test_loose_directory_and_symlink_are_rejected(self):
        target = self.root / "credentials"
        prepare_credentials(target)
        target.chmod(0o755)
        with self.assertRaises(ValueError):
            prepare_credentials(target)
        target.chmod(0o700)
        link = self.root / "link"
        link.symlink_to(target)
        with self.assertRaises(ValueError):
            prepare_credentials(link)
        with self.assertRaises(ValueError):
            verify_credentials(link)
