"""Read the exact prepared path that will be mounted by the native runtime."""

import hashlib
import json
import sys
from pathlib import Path

CONTAINER_HOME = Path("/var/lib/xian/malachite")
GENESIS = Path("app/config/genesis.json")
NATIVE_GENESIS = Path("genesis.json")
SEED = Path("app/replay-seed")
DATA = Path("app/xian/lmdb/data.mdb")
NATIVE_PATHS = (NATIVE_GENESIS, SEED, Path("app/replay.sock"))
CONFIG = Path("node.json")
PERSISTENT_PATHS = (
    CONFIG,
    Path("peer-tls.key"),
    GENESIS,
    Path("app/config/xian.toml"),
    DATA,
    DATA.with_name("lock.mdb"),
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


def genesis_digest(path: Path) -> str:
    with path.open("rb") as genesis:
        digest = hashlib.sha256()
        for block in iter(lambda: genesis.read(128 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def native_genesis(home: Path, action: str) -> str:
    digest = genesis_digest(home / NATIVE_GENESIS)
    if action == "verify" and not (home / "app").exists():
        # Verify the signed image before it may initialize a fresh home.
        return digest
    if (home / SEED).read_bytes() != digest.encode() or genesis_digest(home / GENESIS) != digest:
        raise ValueError("native application genesis differs from the prepared home")
    data = home / DATA
    if not data.is_file() or data.stat().st_nlink != 1:
        raise ValueError("expected an initialized private native application store")
    return digest


def read_home(home: Path, runtime="integrated", action="deploy") -> dict:
    # A host symlink can point to different bytes or an ephemeral store inside Docker.
    if runtime not in ("integrated", "native"):
        raise ValueError("unknown application runtime")
    extra = NATIVE_PATHS if runtime == "native" else ()
    for relative in PERSISTENT_PATHS + extra:
        if not direct_path(home, relative):
            raise ValueError(f"prepared home path contains a symlink: {relative}")
    digest = native_genesis(home, action) if runtime == "native" else genesis_digest(home / GENESIS)
    raw = (home / CONFIG).read_bytes()
    config = json.loads(raw)
    return {
        "genesis_sha256": digest,
        "config": config,
        "config_sha256": hashlib.sha256(raw).hexdigest(),
        "signing_state_is_persistent": signing_state_is_persistent(home, config),
    }


if __name__ == "__main__":
    print(json.dumps(read_home(Path(sys.argv[1]), *sys.argv[2:])))
