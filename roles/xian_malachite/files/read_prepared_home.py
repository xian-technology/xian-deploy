"""Read the exact prepared path that will be mounted by the native runtime."""

import hashlib
import json
import sys
from pathlib import Path


def read_home(home: Path) -> dict:
    digest = hashlib.sha256()
    with (home / "app/config/genesis.json").open("rb") as genesis:
        for block in iter(lambda: genesis.read(128 * 1024), b""):
            digest.update(block)
    with (home / "node.json").open(encoding="utf-8") as config:
        return {"genesis_sha256": digest.hexdigest(), "config": json.load(config)}


if __name__ == "__main__":
    print(json.dumps(read_home(Path(sys.argv[1]))))
