"""Provision per-database secrets once in the private runtime directory."""

import os
from pathlib import Path
import re
import secrets
import stat
import sys
import tempfile

NAMES = ("xian_admin", "xian_bds", "xian_reader")


def prepare_credentials(directory):
    if directory.exists() or directory.is_symlink():
        verify_credentials(directory)
        return False

    # Postgres and PostGraphile run with different UIDs. Give each container
    # only its own read-only files, with no host access past the 0700 parent.
    with tempfile.TemporaryDirectory(dir=directory.parent) as temp:
        for name in NAMES:
            path = Path(temp, name)
            path.write_text(secrets.token_hex(32), encoding="ascii")
            path.chmod(0o444)
        os.rename(temp, directory)
    return True


def verify_credentials(directory):
    metadata = directory.lstat()
    if not stat.S_ISDIR(metadata.st_mode):
        raise ValueError("expected a direct credential directory")
    if metadata.st_uid != os.geteuid() or metadata.st_mode & 0o777 != 0o700:
        raise ValueError("expected private credential directory")
    for name in NAMES:
        path = directory / name
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError(f"restore the original credential {name}")
        if not re.fullmatch(r"[a-f0-9]{64}", path.read_text(encoding="ascii")):
            raise ValueError(f"invalid credential {name}")


if __name__ == "__main__":
    location = Path(sys.argv[1])
    if sys.argv[2] == "deploy":
        print("created" if prepare_credentials(location) else "existing")
    else:
        verify_credentials(location)
