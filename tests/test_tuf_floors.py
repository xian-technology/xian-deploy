"""Client rollback invariants, independent of the signature provider."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

FILES = Path(__file__).absolute().parents[1] / "roles/xian_malachite/files"
with patch.object(sys, "path", [str(FILES), *sys.path]):
    from release_trust import advance, check_references
    from tuf.api.metadata import MetaFile


def entry(version, digest="a"):
    return MetaFile(version, 1, {"sha256": digest * 64})


class MetadataHistoryTest(unittest.TestCase):
    def test_role_versions_cannot_repeat_with_new_content(self):
        def role(version, data):
            return SimpleNamespace(
                signed=SimpleNamespace(version=version), signed_bytes=data
            )

        current = role(3, b"one")
        advance(None, current)
        advance(current, current)
        advance(current, role(4, b"two"))
        for candidate in (role(2, b"one"), role(3, b"two")):
            with self.assertRaises(ValueError):
                advance(current, candidate)

    def test_snapshot_cannot_drop_rewind_or_rebind_metadata(self):
        previous = {"releases.json": entry(3)}
        check_references(previous, previous)
        check_references(previous, {"releases.json": entry(4, "b")})
        for candidate in (
            {},
            {"releases.json": entry(2)},
            {"releases.json": entry(3, "b")},
        ):
            with self.assertRaises(ValueError):
                check_references(previous, candidate)
