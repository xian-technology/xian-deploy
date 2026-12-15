"""Local signing state must live on the prepared-home bind mount."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parents[1] / "roles/xian_malachite/files"))
from read_prepared_home import read_home


class JournalPathTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        genesis = self.home / "app/config/genesis.json"
        genesis.parent.mkdir(parents=True)
        genesis.write_text("{}")

    def persistent(self, **config):
        (self.home / "node.json").write_text(json.dumps(config))
        return read_home(self.home)["signing_state_is_persistent"]

    def test_replica_and_remote_signer_have_no_local_journal(self):
        (self.home / "validator.key.signing.redb").symlink_to("/tmp/missing")
        self.assertTrue(self.persistent())
        self.assertTrue(self.persistent(remote_signer={"socket": "signer.sock"}))
        self.assertFalse(self.persistent(validator_key="validator.key"))

    def test_default_and_explicit_locations_within_the_mount(self):
        self.assertTrue(self.persistent(validator_key="validator.key"))
        for path in ("signing.redb", "data/signing.redb", "/var/lib/xian/malachite/signing.redb"):
            with self.subTest(path=path):
                self.assertTrue(self.persistent(validator_key="validator.key", signing_state=path))

    def test_rejects_journals_outside_the_mount_and_indirect_paths(self):
        (self.home / "elsewhere").symlink_to("/tmp")
        for path in ("", ".", "../state", "/run/state", "elsewhere/state", "data/../state"):
            with self.subTest(path=path):
                self.assertFalse(self.persistent(validator_key="validator.key", signing_state=path))

    def test_preflight_refuses_indirect_configuration_or_store_paths(self):
        (self.home / "node.json").write_text("{}")
        (self.home / "consensus").mkdir()
        for relative in (
            "node.json", "app", "app/config", "app/config/genesis.json",
            "app/config/xian.toml", "app/xian", "consensus", "consensus/chain.redb",
            "consensus/consensus.wal",
        ):
            with self.subTest(relative=relative):
                source = self.home / relative
                target = self.home / "other"
                if source.exists():
                    source.rename(target)
                source.symlink_to(target)
                try:
                    with self.assertRaisesRegex(ValueError, "symlink"):
                        read_home(self.home)
                finally:
                    source.unlink()
                    if target.exists():
                        target.rename(source)
