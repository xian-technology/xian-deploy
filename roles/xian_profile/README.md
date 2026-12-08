# xian_profile

This role loads one canonical node profile JSON file and derives the runtime
facts consumed by the remote deploy playbooks.

Required inventory variable:

- `xian_node_profile`: path to a node profile on the Ansible control machine

The role validates this file with the same
[schema](https://github.com/xian-technology/xian-meta/blob/main/docs/NODE_PROFILE_CONTRACT.md)
as the CLI. Keep JSON booleans and numeric settings unquoted. Generate a full
profile with the CLI before setting deployment-specific inventory values.

The profile is the source of truth for node runtime intent: services, block
policy, pruning, logging, metrics, P2P peers, snapshots, and node
images. Inventory still owns deployment bindings such as remote paths, host
port publishing and secrets.

Set `xian_network_manifest` to the manifest used by `xian node init` for a
pinned network. The runtime role checks the prepared home against the manifest's
`chain_id` and, when present, compares `genesis_sha256` with the SHA-256 of the
installed `config/genesis.json` bytes.

Bootstrap through ordinary replay or a verified full-node-store archive
using `restore-network-snapshot.yml`.
The release manifest binds the upstream source URL, archive SHA256 and optional
commit. Omitting `cometbft_abci_flush_patch_sha256` selects stock CometBFT.
The field selects the approved timer build only with matching upstream pins.
The effective manifest comes from the profile or network. Private inventory
can pin the network manifest and image digest.

The transaction fee policy belongs to the genesis prepared by `xian node init`.
Node profiles that set `tx_fee_mode`, `max_tx_chi`, or `max_block_chi` are rejected.

CometBFT RPC binds to `127.0.0.1` unless `xian_public_rpc_enabled` is true.

The profile's `advanced.metrics.host` and `advanced.metrics.port` choose where
the node's app metrics are published on the host (`xian_app_metrics_bind_host`,
`xian_app_metrics_port`; default `127.0.0.1:9108`), the same meaning as in
`xian-cli` and `xian-stack`. Inside the container the node always listens on
`0.0.0.0:9108`, which is also the in-network Prometheus target.

BDS deployments must provide `xian_bds_password` from a private inventory,
vault, or secret manager; it is the only source of the BDS password (see
[docs/SECRETS.md](../../docs/SECRETS.md)). Empty values and weak example
passwords are rejected before runtime files are rendered. Profiles carry no
BDS password, and unknown profile keys (for example `services.bds.password`)
fail by name.

By default, remote runtime paths are derived from `xian_deploy_root`:
`xian_runtime_dir`, `xian_cometbft_home`, `xian_bds_data_dir`,
`xian_bds_spool_dir`, and `xian_monitoring_dir`. Private inventories should
set only `xian_deploy_root` unless a host needs a non-standard path layout.

Remote deployment requires `node_image_mode=registry` and a
`node_integrated_image` reference in the profile.
