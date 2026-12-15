"""Offline Xian Malachite release approval with OpenSSL 3.5 or later."""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ALGORITHM = "SLH-DSA-SHA2-192s"
# DER SubjectPublicKeyInfo header for id-slh-dsa-sha2-192s and a 48-byte key.
SPKI = bytes.fromhex("3040300b0609608648016503040316033100")
SIGNATURE_BYTES = 16224
DOMAIN = b"XIAN-MALACHITE-RELEASE\x00\x01"
THRESHOLD = 3
SIGNERS = 5


def openssl(*args, check=True):
    return subprocess.run(
        ["openssl", *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=check,
    )


def public_key(key):
    mode = key.lstat().st_mode
    if not stat.S_ISREG(mode) or mode & 0o077:
        raise ValueError("use a private regular key file with mode 0600")
    encoded = openssl("pkey", "-in", key, "-pubout", "-outform", "DER").stdout
    if not encoded.startswith(SPKI) or len(encoded) != len(SPKI) + 48:
        raise ValueError(f"expected {ALGORITHM}")
    return encoded[len(SPKI) :].hex()


def keygen(key):
    secret = openssl("genpkey", "-algorithm", ALGORITHM).stdout
    with os.fdopen(
        os.open(key, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
    ) as file:
        file.write(secret)
        file.flush()
        os.fsync(file.fileno())
    print(public_key(key))


def statement(args):
    if not re.fullmatch(r"[a-zA-Z0-9._:/-]+@sha256:[0-9a-f]{64}", args.image):
        raise ValueError("an immutable image digest is required")
    if not 1 <= args.sequence < 2**63:
        raise ValueError("a positive release sequence is required")
    if args.expires <= int(time.time()):
        raise ValueError("release approval expired")
    raw = args.manifest.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if args.action == "verify" and digest != args.manifest_sha256:
        raise ValueError("manifest digest differs from inventory")
    if json.loads(raw)["consensus"] != {"engine": "malachite"}:
        raise ValueError("expected a Malachite release")
    fields = dict(
        manifest_bytes=len(raw),
        image=args.image,
        manifest_sha256=digest,
        sequence=args.sequence,
        expires=args.expires,
    )
    return DOMAIN + json.dumps(fields, sort_keys=True, separators=(",", ":")).encode(
        "ascii"
    )


def sign(args, payload):
    pin = public_key(args.key)
    signature = openssl(
        "pkeyutl", "-sign", "-rawin", "-inkey", args.key, "-in", payload
    ).stdout
    if len(signature) != SIGNATURE_BYTES:
        raise ValueError("unexpected signature length")
    output = args.signatures / f"{pin}.sig"
    with output.open("xb") as file:
        file.write(signature)
    print(output)


def approved(pin, signatures, payload):
    source = signatures / f"{pin}.sig"
    if not source.is_file() or source.is_symlink():
        return False
    with source.open("rb") as file:
        raw = file.read(SIGNATURE_BYTES + 1)
    if len(raw) != SIGNATURE_BYTES:
        return False
    signature = payload.parent / "signature"
    signature.write_bytes(raw)
    public = payload.parent / "public.der"
    public.write_bytes(SPKI + bytes.fromhex(pin))
    result = openssl(
        "pkeyutl",
        "-verify",
        "-rawin",
        "-pubin",
        "-keyform",
        "DER",
        "-inkey",
        public,
        "-sigfile",
        signature,
        "-in",
        payload,
        check=False,
    )
    return result.returncode == 0


def remember(path, sequence, digest):
    # One controller-owned database per release channel. Serialize concurrent
    # playbook workers and commit the floor before a new image can be pulled.
    db = sqlite3.connect(path)
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE IF NOT EXISTS approvals (version INTEGER PRIMARY KEY, digest TEXT NOT NULL)"
            )
            head = db.execute(
                "SELECT version, digest FROM approvals ORDER BY version DESC LIMIT 1"
            ).fetchone()
            if head == (sequence, digest):
                return
            if head and head[0] >= sequence:
                raise ValueError(
                    "release rollback or conflicting statement at this sequence"
                )
            db.execute("INSERT INTO approvals VALUES (?, ?)", (sequence, digest))
    finally:
        db.close()


def verify(args, payload):
    pins = json.loads(args.pins.read_bytes())
    if (
        not isinstance(pins, list)
        or len(pins) != SIGNERS
        or not all(
            isinstance(pin, str) and re.fullmatch("[0-9a-f]{96}", pin) for pin in pins
        )
        or len(set(pins)) != SIGNERS
    ):
        raise ValueError("expected five distinct pinned SLH-DSA-SHA2-192s public keys")
    valid = [pin for pin in pins if approved(pin, args.signatures, payload)]
    if len(valid) < THRESHOLD:
        raise ValueError(f"release threshold not met ({len(valid)}/{THRESHOLD})")
    if args.state:
        remember(
            args.state, args.sequence, hashlib.sha256(payload.read_bytes()).hexdigest()
        )
    print(json.dumps({"approved_by": valid, "sequence": args.sequence}))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = parser.add_subparsers(dest="action", required=True)
    generate = actions.add_parser("keygen", allow_abbrev=False)
    generate.add_argument("--key", required=True, type=Path)
    signer = actions.add_parser("sign", allow_abbrev=False)
    signer.add_argument("--key", required=True, type=Path)
    verifier = actions.add_parser("verify", allow_abbrev=False)
    verifier.add_argument(
        "--state", type=Path, help="advance the controller's durable release floor"
    )
    verifier.add_argument("--pins", type=Path, required=True)
    verifier.add_argument("--manifest-sha256", required=True)
    for sub in signer, verifier:
        sub.add_argument("--image", required=True)
        sub.add_argument("--manifest", type=Path, required=True)
        sub.add_argument("--sequence", type=int, required=True)
        sub.add_argument("--expires", type=int, required=True)
        sub.add_argument("--signatures", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "keygen":
        keygen(args.key)
        return
    with tempfile.TemporaryDirectory() as work:
        payload = Path(work) / "statement"
        payload.write_bytes(statement(args))
        if args.action == "sign":
            sign(args, payload)
        else:
            verify(args, payload)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError:
        sys.exit(
            "OpenSSL operation failed. Check the key and SLH-DSA support (OpenSSL 3.5+)."
        )
    except (sqlite3.Error, OSError, ValueError, TypeError, KeyError) as error:
        sys.exit(str(error))
