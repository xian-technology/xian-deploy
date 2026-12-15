"""Read the exact prepared path that will be mounted by the native runtime."""

import hashlib
import json
import sys
from pathlib import Path

CONTAINER_HOME = Path("/var/lib/xian/malachite")
GENESIS = Path("app/config/genesis.json")
CONFIG = Path("node.json")
PERSISTENT_PATHS = (
    CONFIG,
    Path("peer-tls.key"),
    GENESIS,
    Path("app/config/xian.toml"),
    Path("app/xian"),
    Path("consensus/chain.redb"),
    Path("consensus/consensus.wal"),
)


def direct_path(home: Path, relative: Path) -> bool:
    if not relative.parts or ".." in relative.parts:
        return False
    path = home
    for part in relative.parts:
        path /= part
        if path.is_symlink():
            return False
    return True


def signing_state_is_persistent(home: Path, config: dict) -> bool:
    if not config.get("validator_key"):
        return True
    journal = config.get("signing_state")
    if journal is None:
        journal = config["validator_key"] + ".signing.redb"
    # Rust resolves relative paths beside node.json. Only this volume survives
    # container replacement, and symlinks may resolve differently inside it.
    try:
        relative = (CONTAINER_HOME / journal).relative_to(CONTAINER_HOME)
    except ValueError:
        return False
    return direct_path(home, relative)


def read_home(home: Path) -> dict:
    # A host symlink can point to different bytes or an ephemeral store inside Docker.
    for relative in PERSISTENT_PATHS:
        if not direct_path(home, relative):
            raise ValueError(f"prepared home path contains a symlink: {relative}")
    digest = hashlib.sha256()
    with (home / GENESIS).open("rb") as genesis:
        for block in iter(lambda: genesis.read(128 * 1024), b""):
            digest.update(block)
    raw = (home / CONFIG).read_bytes()
    config = json.loads(raw)
    return {
        "genesis_sha256": digest.hexdigest(),
        "config": config,
        "config_sha256": hashlib.sha256(raw).hexdigest(),
        "signing_state_is_persistent": signing_state_is_persistent(home, config),
    }


if __name__ == "__main__":
    print(json.dumps(read_home(Path(sys.argv[1]))))
