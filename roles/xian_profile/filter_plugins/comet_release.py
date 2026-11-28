"""Translate release-manifest schema 1 into a bounded local binary-version check."""

import re

TIMER_FIELD = "cometbft_abci_flush_patch_sha256"
TIMER_SHA256 = "cd1b4d4fc38d108ad57e557cb9d15a0cdce044c2c2c21324166dee39e2cc8d00"
SOURCE_COMMIT = "0880b4d378f347ab16e54ec677ff50d803f37d62"
TIMER_SOURCE = {
    "cometbft_version": "0.40.0",
    "cometbft_source_commit": SOURCE_COMMIT,
    "cometbft_source_url": "https://codeload.github.com/cometbft/cometbft/tar.gz/"
    + SOURCE_COMMIT,
    "cometbft_source_sha256": "c421c1461494d4e1e922a334f1899aab2f638e990a465316ed6e2437a8d71a66",
}
TAG_SOURCE = {
    "cometbft_version": "0.39.3",
    "cometbft_source_url": "https://github.com/cometbft/cometbft/archive/refs/tags/v0.39.3.tar.gz",
    "cometbft_source_sha256": "f674a39ce3bdb3f62ac547a1c3296142ef1433f56fff185055c50a38b3afeee8",
}


def _schema_one_build(manifest):
    if not isinstance(manifest, dict) or not isinstance(manifest.get("build"), dict):
        raise ValueError(
            "expected a schema-1 node_release_manifest with a build object"
        )
    schema = manifest.get("schema_version")
    if isinstance(schema, bool) or not isinstance(schema, int) or schema != 1:
        raise ValueError("expected a schema-1 node_release_manifest")
    return manifest["build"]


def _validate_source(build):
    for field in TAG_SOURCE:
        if not isinstance(build.get(field), str) or not build[field]:
            raise ValueError(f"missing {field} in release build")
    if not re.fullmatch("[0-9a-fA-F]{64}", build["cometbft_source_sha256"]):
        raise ValueError("invalid cometbft_source_sha256")
    if "cometbft_source_commit" in build:
        commit = build["cometbft_source_commit"]
        if not isinstance(commit, str) or not re.fullmatch("[0-9a-f]{40}", commit):
            raise ValueError("invalid cometbft_source_commit")


def _validate_patch(build):
    for field in build:
        if (
            field.startswith("cometbft_")
            and field != TIMER_FIELD
            and ("patch" in field or "history" in field)
        ):
            raise ValueError(f"unsupported CometBFT build field: {field}")
    if TIMER_FIELD in build:
        if build[TIMER_FIELD] != TIMER_SHA256 or any(
            build.get(k) != v for k, v in TIMER_SOURCE.items()
        ):
            raise ValueError(
                "the CometBFT timer patch requires the approved digest and upstream source"
            )


def version_pattern(manifest):
    if manifest is None:
        return ""
    build = _schema_one_build(manifest)
    _validate_source(build)
    _validate_patch(build)
    commit = build.get("cometbft_source_commit")
    if TIMER_FIELD in build:
        version = "0.39.0+" + SOURCE_COMMIT + ".xian." + TIMER_SHA256
    elif commit == SOURCE_COMMIT:
        version = "0.39.0+" + SOURCE_COMMIT
    elif not commit and all(build.get(k) == v for k, v in TAG_SOURCE.items()):
        version = "0.39.0"
    elif commit:
        return r"^[0-9]+\.[0-9]+\.[0-9]+\+" + commit + r"\Z"
    else:
        # Some old manifests have only a source tag. No source hash can be
        # inferred from the binary's self-reported bare upstream semver.
        return r"^[0-9]+\.[0-9]+\.[0-9]+\Z"
    return "^" + re.escape(version) + r"\Z"


def source_identity(manifest):
    fields = (*TIMER_SOURCE, TIMER_FIELD)
    return {key: manifest["build"].get(key) for key in fields}


class FilterModule:
    def filters(self):
        return {
            "xian_comet_version_pattern": version_pattern,
            "xian_comet_source": source_identity,
        }
