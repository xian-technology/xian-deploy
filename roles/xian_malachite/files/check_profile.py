"""Fail closed on divergence between inventory profile and prepared native home."""

import hashlib
import json
from pathlib import Path
import sys
import tomllib


def check_signing(home, config, profile):
    validator = profile == "validator"
    local = config.get("validator_key") is not None
    remote = config.get("remote_signer") is not None
    if local + remote != int(validator):
        raise ValueError("profile requires exactly one signer for a validator and none for replicas")
    if not local and (home / "validator.key").exists():
        raise ValueError("remove the unused validator key from this prepared home")
    policy = config.get("retention", {}).get("profile", "archive")
    permitted = {"archive"}
    if profile != "archive":
        permitted.add("validator" if validator else "replica")
    if policy not in permitted:
        raise ValueError("retention setting does not match the selected profile")


def check_indexer(app, indexer):
    if app.get("bds_enabled", False) is not indexer:
        raise ValueError("BDS must be enabled only on the indexer profile")
    if not indexer:
        if "bds" in app:
            raise ValueError("BDS settings belong only on the indexer")
        return
    bds = app.get("bds", {})
    required = {
        "port": 55432,
        "password_file": "/run/secrets/xian_bds",
        "rpc_url": "http://127.0.0.1:26657",
    }
    defaults = {"host": "127.0.0.1", "database": "xian", "user": "xian", "catchup_enabled": True}
    settings = defaults | bds
    for name, value in (required | defaults).items():
        if settings.get(name) != value:
            raise ValueError(f"indexer requires the local BDS setting for {name}")
    if "dsn" in bds:
        raise ValueError("BDS connection overrides are not allowed")


def check_profile(home, config, profile, private_ip, digest, runtime="integrated"):
    check_signing(home, config, profile)
    if config.get("metrics_addr") != f"{private_ip}:26660":
        raise ValueError("prepare the node with --metrics on its private interface")
    if runtime == "native":
        if profile == "indexer" or (home / "app/config/xian.toml").exists():
            raise ValueError("the native validator image does not run the integrated application")
        return
    raw = (home / "app/config/xian.toml").read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("xian.toml does not match xian_malachite_app_sha256")
    app = tomllib.loads(raw.decode("utf-8"))
    if app.get("metrics_enabled") is not True or app.get("metrics_host") != private_ip:
        raise ValueError("application metrics must be enabled on the approved private interface")
    if app.get("metrics_port", 9108) != 9108:
        raise ValueError("application metrics must use port 9108")
    check_indexer(app, profile == "indexer")


if __name__ == "__main__":
    root = Path(sys.argv[1])
    try:
        runtime = Path(sys.argv[5]).resolve()
        if runtime.is_relative_to(root.resolve()) or root.resolve().is_relative_to(runtime):
            raise ValueError("the node home and runtime must be separate directories")
        check_profile(root, json.loads((root / "node.json").read_bytes()), *sys.argv[2:5], *sys.argv[6:])
    except (ValueError, OSError, TypeError, AttributeError) as error:
        raise SystemExit(f"Invalid deployment profile: {error}") from None
