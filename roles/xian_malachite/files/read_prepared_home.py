"""Read the exact prepared path that will be mounted by the native runtime."""

import hashlib
import json
import sys
from pathlib import Path

CONTAINER_HOME = Path("/var/lib/xian/malachite")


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
    if not relative.parts or ".." in relative.parts:
        return False
    path = home
    for part in relative.parts:
        path /= part
        if path.is_symlink():
            return False
    return True


def read_home(home: Path) -> dict:
    digest = hashlib.sha256()
    with (home / "app/config/genesis.json").open("rb") as genesis:
        for block in iter(lambda: genesis.read(128 * 1024), b""):
            digest.update(block)
    with (home / "node.json").open(encoding="utf-8") as source:
        config = json.load(source)
    return {
        "genesis_sha256": digest.hexdigest(),
        "config": config,
        "signing_state_is_persistent": signing_state_is_persistent(home, config),
    }


if __name__ == "__main__":
    print(json.dumps(read_home(Path(sys.argv[1]))))
