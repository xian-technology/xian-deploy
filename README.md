# xian-deploy

`xian-deploy` is the remote deployment layer for Xian nodes on Linux hosts.
It uses Ansible to deploy released `xian-node` images and prepared
node-home archives to remote machines, rather than cloning and building Xian
source on the target.

It pairs with `xian-cli` (which prepares node homes) and with `xian-stack`
(which publishes the runtime images this repo deploys).

## Deployment Flow

```mermaid
flowchart LR
  CLI["xian-cli prepares node home"] --> Archive["Node-home archive"]
  Stack["xian-stack publishes images"] --> Images["Released xian-node images"]
  Profile["Node profile JSON"] --> Playbooks["xian-deploy playbooks"]
  Inventory["Inventory and deploy bindings"] --> Playbooks
  Archive --> Playbooks
  Images --> Playbooks
  Playbooks --> Host["Remote Linux host"]
  Host --> Runtime["Docker Compose runtime"]
  Runtime --> Health["Health and smoke checks"]
```

## Quick Start

For a fresh Malachite network, use the [native runtime instructions](roles/xian_malachite/README.md)
to prepare and deploy a signed node image. The commands below apply to CometBFT.

```bash
ansible-playbook playbooks/bootstrap.yml      # prepare host for Docker-based Xian runtime
ansible-playbook playbooks/push-home.yml      # upload a prepared node-home archive
ansible-playbook playbooks/deploy.yml         # start or reconfigure the released node runtime
ansible-playbook playbooks/health.yml         # run remote health checks
```

That flow assumes:

- `xian node init` has prepared a node home with `config/genesis.json` and
  you have archived the contents for upload
- `xian_node_profile` points at the canonical node profile for each host
- `xian_network_manifest` points at the preparation manifest when the
  network pins `genesis_sha256`
- inventory and group vars are set for published ports, secrets, and
  `xian_deploy_root` or explicit path overrides
- the target uses released Xian images, not local source builds

## Principles

- **Deploy released artifacts.** No source checkouts on the target host. The
  node runs the same images that `xian-stack` builds and signs.
- **Profile-driven runtime.** The node profile is the source of truth for
  runtime intent: enabled services, block policy, monitoring posture,
  metrics, P2P peers, snapshots, and node images.
- **Inventory for deploy bindings.** Inventory owns host paths, published
  ports, secrets and resource limits. The example
  inventory sets `xian_deploy_root`; derived paths come from role defaults
  unless a private inventory deliberately overrides them. Inventory should not
  duplicate profile runtime settings.
- **Composable flows.** Bootstrap, deploy, upgrade, health, restart, smoke,
  and full-store snapshot recovery are separate playbooks.
- **Optional layers stay optional.** Dashboard, BDS, and monitoring layer on
  top of the core node runtime; nothing in this repo forces them on.
- **Node-home preparation is elsewhere.** `xian-cli` owns generating and
  patching node homes. This repo only ships them and runs them.

## Key Directories

- `playbooks/` — operator entrypoints: `bootstrap.yml`, `push-home.yml`,
  `deploy.yml`, `upgrade.yml`, `health.yml`, `smoke.yml`, `status.yml`,
  `restart.yml`, `stop.yml`, `restore-network-snapshot.yml`.
- `roles/` — reusable deployment roles:
  - `host_hardening/` — conservative host hardening baseline and opt-in SSH/firewall controls.
  - `docker_host/` — Docker bootstrap and base runtime packages.
  - `xian_profile/` — node-profile loading and deploy fact derivation.
  - `xian_node_home/` — node-home upload, layout, and permission rules.
  - `xian_runtime/` — Compose rendering and runtime lifecycle.
- `inventories/` — example inventory layout and shared group variables.
- `collections/` — vendored Ansible collections used by the playbooks.
- `docs/` — architecture, operations, and example deployment notes.

## Common Playbooks

| Playbook                          | Purpose                                                    |
| --------------------------------- | ---------------------------------------------------------- |
| `playbooks/bootstrap.yml`         | prepare hosts for the Docker-based Xian runtime            |
| `playbooks/push-home.yml`         | upload a prepared node-home archive                        |
| `playbooks/deploy.yml`            | start or reconfigure the released node runtime             |
| `playbooks/upgrade.yml`           | roll forward host by host, gated on synced RPC             |
| `playbooks/restart.yml`           | restart the runtime services                               |
| `playbooks/stop.yml`              | stop the runtime services                                  |
| `playbooks/status.yml`            | inspect remote runtime status                              |
| `playbooks/health.yml`            | run remote health checks                                   |
| `playbooks/smoke.yml`             | run remote smoke tests                                     |
| `playbooks/restore-network-snapshot.yml` | stop, restore the profile's signed snapshot, start |

Generate node profiles from the matching `xian-configs/templates/` starter and
set `xian_node_profile` per host as described in `docs/EXAMPLES.md`.

Release manifests can select stock CometBFT or the pinned ABCI flush-timer patch.
Deploy, restart and health check the selected binary version when the profile or
network includes a release manifest. Deploy and restart also validate the
installed CometBFT configuration and require P2P application state sync to
be disabled. Bootstrap through ordinary replay or use
`restore-network-snapshot.yml` with a verified full-node-store snapshot.

Full-store restore consumes the profile's `snapshot_url` and trusted
`snapshot_signing_keys`, stops the node, and delegates signature, chain/genesis,
application-root, checkpoint and complete-store verification to `xian-abci`.
Recipient keys and signing state are preserved. Snapshot trust rests on the
configured signer; it does not independently replay every block. App-only
snapshot exports are offline APIs for analysis.

### Pin a release independently

Set `xian_trusted_release` in the private controller inventory when the
distribution channel alone must not be able to change the node binary or
bootstrap trust. Supply the exact digest-qualified `node_image` and the
`network_manifest_sha256` of the reviewed file, including its final newline.
The approved manifest must contain a chain ID and a lowercase `genesis_sha256`.
For example, compute the file digest with `shasum -a 256 manifest.json`.

Distribute the pair by an independent authenticated channel, such as physical
handoff of the private inventory. An upgrade requires an explicit replacement
of the approved pin. The restore image comes from the same profile, and the
genesis check binds the installed home to the approved manifest. Keep the
controller, Docker host and its administration channel inside the trust
boundary. A compromised host can run arbitrary software.

## Validation

Keep `xian-meta` and `xian-stack` as sibling checkouts for the shared
profile fixtures and runtime validation assets.

```bash
make validate
```

This validates playbook syntax and deployment structure, not a live remote
host. Live deployment is verified by running the playbooks against actual
hosts.

## Related Docs

- [AGENTS.md](AGENTS.md) — repo-specific guidance for AI agents and contributors
- [docs/README.md](docs/README.md) — index of internal docs
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — major components and dependency direction
- [docs/BACKLOG.md](docs/BACKLOG.md) — open work and follow-ups
- [docs/OPERATIONS.md](docs/OPERATIONS.md) — operator runbooks and remote workflows
- [docs/EXAMPLES.md](docs/EXAMPLES.md) — example inventory shapes and profile-driven deploy usage
