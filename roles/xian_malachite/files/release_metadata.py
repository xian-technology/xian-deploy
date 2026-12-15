"""Xian TUF profile, offline metadata creation and consistent snapshot publication."""

import json
import os
import tempfile
import re
from datetime import datetime, timezone

from tuf.api.metadata import (
    DelegatedRole,
    Delegations,
    MetaFile,
    Metadata,
    Role,
    Root,
    Signature,
    Snapshot,
    TargetFile,
    Targets,
    Timestamp,
)

from release_keys import SIGNATURE_BYTES, SlhKey, key_for

TOP = ("root", "targets", "snapshot", "timestamp")
SCOPES = {"releases": "releases/*/*", "checkpoints": "checkpoints/*/*"}
RELEASE = "releases/malachite/release-manifest.json"
CHECKPOINT = "checkpoints/malachite/checkpoint.json"
LIMIT = 1024 * 1024


def read_file(path, maximum=LIMIT):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"expected regular file {path.name}")
    with path.open("rb") as source:
        raw = source.read(maximum + 1)
    if len(raw) > maximum:
        raise ValueError("file exceeds size limit")
    return raw


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON field")
    return result


def delegated(name):
    return re.fullmatch(r"(releases|checkpoints)(-[a-z0-9]+)*", name)


def check_threshold(name, threshold, count):
    if type(threshold) is not int:
        raise ValueError("expected an integer threshold")
    if name in ("timestamp", "snapshot"):
        if not 1 <= threshold <= count <= 5:
            raise ValueError("invalid online threshold")
    elif count != 5 or threshold != 3:
        raise ValueError("expected three of five keys")


def authorities(keys, roles):
    used = set()
    for name, role in roles.items():
        ids = set(role.keyids)
        if len(ids) != len(role.keyids) or used & ids:
            raise ValueError("each role requires distinct keys")
        check_threshold(name, role.threshold, len(ids))
        used.update(ids)
    if used != keys.keys() or any(not isinstance(key, SlhKey) for key in keys.values()):
        raise ValueError("expected only assigned SLH-DSA keys")
    return used


def allowed_scope(parent, child, paths):
    if parent == "targets":
        return paths == [SCOPES[child]]
    prefix = parent.split("-")[0] + "/"
    return (
        paths
        and delegated(child)
        and child.startswith(parent + "-")
        and all(p.startswith(prefix) and ".." not in p for p in paths)
    )


def check_artifacts(role, obj):
    if role == "targets":
        if obj.targets or not obj.delegations:
            raise ValueError("top-level targets must delegate all artifacts")
        if set(obj.delegations.roles or {}) != set(SCOPES):
            raise ValueError("missing release or checkpoint delegation")
    else:
        allowed = RELEASE if role.split("-")[0] == "releases" else CHECKPOINT
        if set(obj.targets) - {allowed}:
            raise ValueError("artifact outside delegated namespace")


def check_delegations(role, obj):
    check_artifacts(role, obj)
    delegation = obj.delegations
    if not delegation:
        return set()
    if not delegation.roles or delegation.succinct_roles:
        raise ValueError("explicit path delegations required")
    for child, rule in delegation.roles.items():
        if not rule.terminating or not allowed_scope(role, child, rule.paths):
            raise ValueError("invalid delegation scope")
    return authorities(delegation.keys, delegation.roles)


def check_meta(meta):
    if (
        not meta.length
        or meta.length > LIMIT
        or not meta.hashes
        or "sha256" not in meta.hashes
    ):
        raise ValueError("metadata requires bounded length and SHA-256")


def check_snapshot(obj):
    if "targets.json" not in obj.meta:
        raise ValueError("missing top-level targets")
    for name, meta in obj.meta.items():
        if name != "targets.json" and not (
            name.endswith(".json") and delegated(name[:-5])
        ):
            raise ValueError("unexpected snapshot entry")
        check_meta(meta)


def check_type(role, obj):
    expected = {
        "root": Root,
        "timestamp": Timestamp,
        "snapshot": Snapshot,
        "targets": Targets,
    }
    if role not in expected and not delegated(role):
        raise ValueError("invalid role name")
    if not isinstance(obj, expected.get(role, Targets)):
        raise ValueError("unexpected metadata type")
    if obj.unrecognized_fields.get("xian_role") != role:
        raise ValueError("wrong signed role")
    if type(obj.version) is not int or not 1 <= obj.version < 2**63:
        raise ValueError("invalid metadata version")


def validate(role, obj):
    check_type(role, obj)
    if role == "root":
        if set(obj.roles) != set(TOP) or obj.consistent_snapshot is not True:
            raise ValueError("invalid root roles or snapshot policy")
        return authorities(obj.keys, obj.roles)
    if role == "timestamp":
        check_meta(obj.snapshot_meta)
    elif role == "snapshot":
        check_snapshot(obj)
    else:
        return check_delegations(role, obj)
    return set()


def decode(raw):
    obj = json.loads(raw, object_pairs_hook=unique)
    doc = Metadata.from_bytes(raw)
    if doc.signed.to_dict() != obj["signed"]:
        raise ValueError("ambiguous metadata serialization")
    return doc


def keyset(policy, names):
    keys, roles = {}, {}
    for name in names:
        public = [key_for(value) for value in policy[name]]
        keys.update({key.keyid: key for key in public})
        threshold = (
            policy.get("thresholds", {}).get(name, 1)
            if name in ("snapshot", "timestamp")
            else 3
        )
        roles[name] = Role([key.keyid for key in public], threshold)
    authorities(keys, roles)
    return keys, roles


def delegation(policy, role):
    rules = SCOPES if role == "targets" else policy.get("children", {}).get(role, {})
    if not rules:
        return None
    keys, roles = keyset(policy, rules)
    return Delegations(
        keys,
        {
            name: DelegatedRole(name, r.keyids, r.threshold, True, paths=[rules[name]])
            for name, r in roles.items()
        },
    )


def references(paths):
    result = {}
    for path in paths:
        raw = read_file(path)
        doc = decode(raw)
        role = doc.signed.unrecognized_fields["xian_role"]
        validate(role, doc.signed)
        name = role + ".json"
        if (
            path.name != f"{doc.signed.version}.{name}"
            or name in result
            or not doc.signatures
        ):
            raise ValueError("expected distinct signed versioned metadata")
        result[name] = MetaFile.from_data(doc.signed.version, raw, ["sha256"])
    return result


def release_info(args):
    if not re.fullmatch(r"[a-zA-Z0-9._:/-]+@sha256:[0-9a-f]{64}", args.image):
        raise ValueError("an immutable image digest is required")
    if not 1 <= args.sequence < 2**63:
        raise ValueError("a positive release sequence is required")
    raw = read_file(args.manifest, 16 * LIMIT)
    if json.loads(raw, object_pairs_hook=unique)["consensus"] != {
        "engine": "malachite"
    }:
        raise ValueError("expected a Malachite release")
    info = TargetFile.from_data(RELEASE, raw, ["sha256"])
    info.unrecognized_fields["custom"] = dict(
        image=args.image, sequence=args.sequence, expires=args.expires
    )
    return info


def build(args):
    policy = json.loads(read_file(args.policy), object_pairs_hook=unique)
    role = args.role
    fields = dict(
        version=args.version,
        expires=datetime.fromtimestamp(args.expires, timezone.utc),
        unrecognized_fields={"xian_role": role},
    )
    if role == "root":
        keys, roles = keyset(policy, TOP)
        return Root(keys=keys, roles=roles, **fields)
    if role == "timestamp":
        meta = references(args.include)
        if set(meta) != {"snapshot.json"}:
            raise ValueError("timestamp requires exactly one snapshot")
        return Timestamp(snapshot_meta=meta["snapshot.json"], **fields)
    if role == "snapshot":
        return Snapshot(meta=references(args.include), **fields)
    targets = {}
    if args.manifest:
        targets[RELEASE] = release_info(args)
    if args.checkpoint:
        targets[CHECKPOINT] = TargetFile.from_data(
            CHECKPOINT, read_file(args.checkpoint), ["sha256"]
        )
    return Targets(targets=targets, delegations=delegation(policy, role), **fields)


def prepare(args):
    signed = build(args)
    validate(args.role, signed)
    if signed.is_expired():
        raise ValueError("metadata expired")
    with args.out.open("xb") as f:
        f.write(Metadata(signed).to_bytes())


def draft(path):
    doc = decode(read_file(path))
    validate(doc.signed.unrecognized_fields["xian_role"], doc.signed)
    if doc.signatures or doc.signed.is_expired():
        raise ValueError("expected fresh unsigned metadata")
    return doc


def publish(args):
    doc = draft(args.metadata)
    role = doc.signed.unrecognized_fields["xian_role"]
    for path in sorted(args.signatures.glob("*.sig")):
        if not re.fullmatch("[a-f0-9]{64}", path.stem):
            raise ValueError("invalid signature key ID")
        raw = read_file(path, SIGNATURE_BYTES)
        if len(raw) != SIGNATURE_BYTES:
            raise ValueError("invalid signature size")
        doc.signatures[path.stem] = Signature(path.stem, raw.hex())
    if not doc.signatures:
        raise ValueError("missing signatures")
    name = (
        "timestamp.json" if role == "timestamp" else f"{doc.signed.version}.{role}.json"
    )
    out = args.repository / name
    raw = doc.to_bytes()
    if len(raw) > LIMIT:
        raise ValueError("metadata too large")
    if role == "timestamp":
        with tempfile.NamedTemporaryFile(dir=args.repository, delete=False) as f:
            f.write(raw)

        os.replace(f.name, out)
    else:
        with out.open("xb") as f:
            f.write(raw)
    print(out)
