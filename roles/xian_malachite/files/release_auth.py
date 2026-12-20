"""Offline Xian TUF metadata ceremony and controller verification."""

import argparse
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

from securesystemslib.exceptions import UnverifiedSignatureError
from release_keys import keygen, sign
from release_metadata import prepare, draft, publish
from release_trust import verify
from tuf.api.exceptions import RepositoryError, DownloadError


def parser():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = cli.add_subparsers(dest="action", required=True)
    generate = actions.add_parser("keygen", allow_abbrev=False)
    generate.add_argument("--key", required=True, type=Path)
    create = actions.add_parser("prepare", allow_abbrev=False)
    create.add_argument("--role", required=True)
    create.add_argument("--policy", type=Path, required=True)
    create.add_argument("--version", type=int, required=True)
    create.add_argument("--include", type=Path, action="append", default=[])
    create.add_argument("--out", type=Path, required=True)
    create.add_argument("--checkpoint", type=Path)
    signer = actions.add_parser("sign", allow_abbrev=False)
    signer.add_argument("--key", type=Path, required=True)
    assemble = actions.add_parser("publish", allow_abbrev=False)
    assemble.add_argument("--repository", type=Path, required=True)
    for sub in signer, assemble:
        sub.add_argument("--metadata", type=Path, required=True)
        sub.add_argument("--signatures", type=Path, required=True)
    release = actions.add_parser("verify", allow_abbrev=False)
    release.add_argument("--runtime", choices=("integrated", "native"))
    release.add_argument("--manifest-sha256", required=True)
    checkpoint = actions.add_parser("verify-checkpoint", allow_abbrev=False)
    checkpoint.add_argument("--checkpoint", type=Path, required=True)
    for sub in release, checkpoint:
        sub.add_argument("--root", type=Path, required=True)
        sub.add_argument("--root-sha256", required=True)
        sub.add_argument("--repository", type=Path, required=True)
        sub.add_argument("--state", type=Path, required=True)
    for sub in release, create:
        sub.add_argument("--expires", type=int, required=True)
        sub.add_argument("--image", required=sub is release)
        sub.add_argument("--manifest", type=Path, required=sub is release)
        sub.add_argument("--sequence", type=int, required=sub is release)
    return cli


def main():
    args = parser().parse_args()
    if args.action == "keygen":
        keygen(args.key)
    elif args.action == "sign":
        sign(args.key, draft(args.metadata).signed_bytes, args.signatures)
    elif args.action == "publish":
        publish(args)
    elif args.action == "prepare":
        prepare(args)
    else:
        if args.action == "verify" and args.expires <= int(time.time()):
            raise ValueError("release approval expired")
        verify(args)


if __name__ == "__main__":
    try:
        main()
    except subprocess.SubprocessError:
        sys.exit(
            "OpenSSL operation failed. Check the key and SLH-DSA support (OpenSSL 3.5+)."
        )
    except (
        UnverifiedSignatureError,
        RepositoryError,
        DownloadError,
        sqlite3.Error,
        OSError,
        ValueError,
        TypeError,
        KeyError,
    ) as error:
        sys.exit(str(error))
