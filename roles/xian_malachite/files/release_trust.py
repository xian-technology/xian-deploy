"""Offline python-tuf updater and controller-owned rollback state."""

import hashlib
import json
import re
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from tuf.api.exceptions import DownloadHTTPError
from tuf.ngclient import Updater, UpdaterConfig
from tuf.ngclient.fetcher import FetcherInterface

from release_metadata import (
    CHECKPOINT,
    LIMIT,
    RELEASE,
    decode,
    read_file,
    release_info,
    validate,
)

BASE = "file:///metadata/"


def advance(old, new):
    if old and (
        new.signed.version < old.signed.version
        or (
            new.signed.version == old.signed.version
            and old.signed_bytes != new.signed_bytes
        )
    ):
        raise ValueError("metadata rollback or conflicting statement")


def check_references(old, new):
    for name, previous in old.items():
        current = new.get(name)
        if current is None or current.version < previous.version:
            raise ValueError("metadata reference rollback")
        if current.version == previous.version and current != previous:
            raise ValueError("metadata reference conflict")


class Offline(FetcherInterface):
    """Only provide bounded metadata from a local bundle. Never open a URL."""

    def __init__(self, repository, trusted):
        self.repository = repository
        self.trusted = trusted.copy()
        self.root = trusted["root"]
        self.keys = validate("root", self.root.signed)

    def update_policy(self, doc, keys):
        for role in ("timestamp", "snapshot"):
            if self.root.signed.roles[role] != doc.signed.roles[role]:
                self.trusted.pop(role, None)
        self.root = doc
        self.keys = keys

    def missing_root(self, version):
        for path in self.repository.glob("*.root.json"):
            if (
                re.fullmatch(r"[0-9]+\.root\.json", path.name)
                and int(path.name.split(".")[0]) > version
            ):
                raise ValueError("missing intermediate root")
        raise DownloadHTTPError("no newer root", 404)

    def check_role(self, role, doc, keys):
        if self.keys & keys:
            raise ValueError("key reused across trust roles")
        self.keys.update(keys)
        prev = self.trusted.get(role)
        advance(prev, doc)
        if prev and role == "snapshot":
            check_references(prev.signed.meta, doc.signed.meta)
        if prev and role == "timestamp" and "snapshot" in self.trusted:
            check_references(
                {"snapshot": prev.signed.snapshot_meta},
                {"snapshot": doc.signed.snapshot_meta},
            )

    def _fetch(self, url):
        name = url.removeprefix(BASE)
        match = re.fullmatch(r"(?:(\d+)\.)?([a-z][a-z0-9-]*)\.json", name)
        if not match:
            raise ValueError("invalid metadata path")
        version, role = match.groups()
        path = self.repository / name
        if role == "root" and not path.exists():
            self.missing_root(int(version))
        raw = read_file(path)
        doc = decode(raw)
        keys = validate(role, doc.signed)
        if version and doc.signed.version != int(version):
            raise ValueError("metadata filename version mismatch")
        if role == "root":
            # The updater verifies both thresholds before requesting another file.
            self.update_policy(doc, keys)
        else:
            self.check_role(role, doc, keys)
        yield raw


def bootstrap(db, args):
    raw = read_file(args.root)
    if hashlib.sha256(raw).hexdigest() != args.root_sha256:
        raise ValueError("bootstrap root digest mismatch")
    initial = decode(raw)
    validate("root", initial.signed)
    db.execute("CREATE TABLE IF NOT EXISTS anchor (digest TEXT NOT NULL)")
    anchor = db.execute("SELECT digest FROM anchor").fetchone()
    if anchor is None:
        db.execute("INSERT INTO anchor VALUES (?)", (args.root_sha256,))
    elif anchor != (args.root_sha256,):
        raise ValueError("bootstrap anchor changed")
    db.execute(
        "CREATE TABLE IF NOT EXISTS trusted (role TEXT PRIMARY KEY, raw BLOB NOT NULL)"
    )
    trusted = {
        name: decode(data) for name, data in db.execute("SELECT role,raw FROM trusted")
    }
    trusted.setdefault("root", initial)
    return trusted


def persist(db, cache, initial):
    # python-tuf writes only authenticated metadata. Persist each validated
    # step even when a subsequent role or target fails.
    current = cache / "root.json"
    if current.exists():
        root = decode(current.read_bytes())
        for role in ("timestamp", "snapshot"):
            if initial.signed.roles[role] != root.signed.roles[role]:
                db.execute("DELETE FROM trusted WHERE role=?", (role,))
    for path in cache.glob("*.json"):
        db.execute(
            "INSERT OR REPLACE INTO trusted VALUES (?,?)",
            (path.stem, path.read_bytes()),
        )


def lookup(db, args):
    target = RELEASE if args.action == "verify" else CHECKPOINT
    trusted = bootstrap(db, args)
    with tempfile.TemporaryDirectory() as work:
        updater = Updater(
            work,
            BASE,
            fetcher=Offline(args.repository, trusted),
            config=UpdaterConfig(timestamp_max_length=LIMIT, root_max_length=LIMIT),
            bootstrap=trusted["root"].to_bytes(),
        )
        try:
            updater.refresh()
            info = updater.get_targetinfo(target)
            if not info:
                raise ValueError("no authorized delegation for target")
            if target == RELEASE:
                approve(db, args, info)
            else:
                info.verify_length_and_hashes(read_file(args.checkpoint))
            return info
        finally:
            # Commit authenticated revocations even when artifact verification
            # failed. The release floor changes only after every check passed.
            persist(db, Path(work), trusted["root"])
            db.commit()


def approve(db, args, info):
    expected = release_info(args)
    digest = expected.hashes["sha256"]
    if digest != args.manifest_sha256:
        raise ValueError("manifest digest differs from inventory")
    if info != expected:
        raise ValueError("release differs from delegated approval")
    # Keep the original release floor across the upgrade from flat approvals.
    fields = dict(
        manifest_bytes=expected.length, manifest_sha256=digest, **expected.custom
    )
    payload = (
        b"XIAN-MALACHITE-RELEASE\x00\x01"
        + json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()
    )
    statement = hashlib.sha256(payload).hexdigest()
    db.execute(
        "CREATE TABLE IF NOT EXISTS approvals (version INTEGER PRIMARY KEY, digest TEXT NOT NULL)"
    )
    head = db.execute(
        "SELECT version,digest FROM approvals ORDER BY version DESC LIMIT 1"
    ).fetchone()
    if head == (args.sequence, statement):
        return
    if head and head[0] >= args.sequence:
        raise ValueError("release rollback or conflicting statement")
    db.execute("INSERT INTO approvals VALUES (?,?)", (args.sequence, statement))


def verify(args):
    with closing(sqlite3.connect(args.state, timeout=60)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        info = lookup(db, args)
        print(json.dumps({"target": info.path, "sha256": info.hashes["sha256"]}))
