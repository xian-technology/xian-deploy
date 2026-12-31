# Native deployment profiles

Choose one role per prepared Linux host. The profile is optional for existing
inventories. Set `xian_malachite_profile` on new hosts to enable the extra
preflight, identity checks and private metrics probes. Use a release that
reports `result.signing` on the status RPC. All profiles use the same
[independently approved release](README.md#offline-release-approval) and
the local RPC at `127.0.0.1:26657`.

| Profile | Identity | Storage and services |
|---|---|---|
| `validator` | Exactly one local or remote signer and an approved validator address | Full history by default. Optional validator retention. Checks Chrony and the signing session. |
| `rpc` | Replica | Full history by default. Optional replica retention. Place any external gateway behind a separately reviewed proxy. |
| `archive` | Replica | Full history only. Health requires the first retained height to be 1. Monitor capacity and verify historical reads independently. |
| `indexer` | Replica | Native BDS follower, dedicated PostgreSQL 18 database and optional gated GraphQL. |

## Runtime selection

The integrated runtime supports all four profiles. With
`xian_malachite_runtime: native`, choose `validator`, `rpc` or `archive` and
follow the [native preparation steps](README.md#python-free-validator).
The native profile requires private consensus metrics on 26660, omits the
Python application metrics on 9108 and does not use `xian.toml` or
`xian_malachite_app_sha256`. Keep monitoring, dashboards and indexing
separate. Both runtimes check signer role, retention and RPC readiness.

## Prepare and pin the integrated runtime

1. Follow the [home preparation guide](README.md). Include `--metrics` with
   `xian node malachite prepare`. Use a separate private runtime directory
   outside the home. Keep one deployment per host. For replicas omit
   the validator address, validator key and remote signer. Do not copy
   validator files onto a replica.
2. Stage `app/config/xian.toml` in the prepared home. Set the private host
   address to match the inventory. This example uses a private address.
3. Review both configuration files. Pin their SHA-256 digests in inventory
   as `xian_malachite_config_sha256` for `node.json` and
   `xian_malachite_app_sha256` for `app/config/xian.toml`. Install Python
   3.14 on each host. The profile, clock, peer and indexer checks use
   `/usr/bin/python3.14`. Set `xian_malachite_profile_python` to the
   absolute interpreter path if it differs. For rootless validators,
   ensure the service account can execute it at startup.
4. Restrict ports 26660 and 9108 to a private monitoring network. Configure
   Prometheus to scrape both `/metrics` endpoints. Use the signed monitoring
   assets from the corresponding stack release.

```toml
metrics_enabled = true
metrics_host = "10.0.0.2"
metrics_port = 9108
```

Archive retention is the default even on validators. To opt in to pruning,
configure the matching native retention policy when preparing the home.
Confirm an independent archive first. Size the window for replay, recovery,
evidence and index outages. A node with previously pruned blocks needs a
complete replay to qualify as an archive. Before serving traffic on an
indexed replica, arrange enough local history for initial indexing or
restore a verified BDS snapshot that overlaps its history.

## Dedicated indexer

Set the following additional host variables in private inventory. Replace
the placeholders with independently verified immutable image references.
The node's approval covers the node image only. Operators must review and
pin the database and GraphQL artifacts separately. Use the official
PostgreSQL 18 image layout and the matching Xian PostGraphile image with
the readiness proxy. Omit the GraphQL variable to keep BDS only.

```yaml
xian_malachite_profile: indexer
xian_malachite_postgres_image: "postgres:18.7@sha256:<approved-digest>"
xian_malachite_graphql_image: "<approved-registry>/xian-postgraphile@sha256:<approved-digest>"
```

Append these settings to the top-level metrics settings above. Other
profiles must omit the BDS table and leave BDS disabled.

```toml
bds_enabled = true

[bds]
host = "127.0.0.1"
port = 55432
user = "xian"
database = "xian"
password_file = "/run/secrets/xian_bds"
rpc_url = "http://127.0.0.1:26657"
```

With Docker, the first deployment creates a root-owned `credentials/`
directory in the runtime and a persistent `indexer-data` volume. With
rootless Podman, `xian-node` owns `~/xian-credentials/` and the
`xian-indexer-data` volume. Keep the credential directory at mode 0700.
Use a direct directory. Deploy, restart and upgrade reject symbolic links
to the directory or any of the three credential files.
Its individual files are mounted read-only and readable
by the container users. Back up the entire directory privately with the
database. Never copy individual credentials to a shared directory or put them
in inventory. Database initialization runs once on an empty volume. Reuse
the original secrets on reinstallation. If credentials are lost, restore them
from the encrypted backup before bringing back the database. Changing a file
alone does not rotate a PostgreSQL role password.

PostgreSQL publishes on loopback port 55432. The node only receives a
non-superuser writer credential. The optional GraphQL container receives a
separate read-only account. It binds to `127.0.0.1:5000` and checks BDS
readiness, reader identity, genesis and the node tip. The role derives the
canonical genesis digest with the pinned node image after verifying the
exact file digest. Expose only the gated proxy through a reviewed gateway.
Keep the database port private.

## Deploy and maintain

Run the [operator playbooks](../../playbooks/README.md) with the approved
inventory. Deploy the first validators together to establish quorum. After
deployment inspect `/status`, `/ready` and both metrics endpoints. On
indexers, check `/bds_status` through ABCI and `/readyz` on the optional
proxy. The role waits for an active worker, healthy database, verified index
with no alerts and exact height agreement. Check the BDS alerts for storage
warnings and follower errors even when the height lag is zero.
If initial catch-up exceeds the retry budget,
keep the existing services running, diagnose lag and run `health.yml` again
after convergence.

Use `upgrade.yml` to replace approved images and `restart.yml` for the
existing deployment. Restart preserves the installed mounts and image pins.
The installed node's profile label must match the requested profile. To
change roles, provision a separate prepared host and follow the approved
handoff process. Never copy or reinitialize active signing state. Keep
validator recovery separate from replica restoration.
