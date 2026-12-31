# xian-deploy

[![CI](https://github.com/xian-technology/xian-deploy/actions/workflows/validate.yml/badge.svg)](https://github.com/xian-technology/xian-deploy/actions/workflows/validate.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

`xian-deploy` is the set of Ansible playbooks that run signed Xian node images on
Linux hosts. Use it to bring up a validator group or a replica, upgrade it host by
host, and check its health.

The images come from [`xian-stack`](https://github.com/xian-technology/xian-stack)
releases. [`xian-cli`](https://github.com/xian-technology/xian-cli) prepares each
node home from an approved genesis.

## Overview

```mermaid
flowchart LR
  Release["Signed image and manifest from xian-stack"] --> Controller["Ansible controller"]
  Approvals["Three of five offline approvals"] --> Controller
  Inventory["Private inventory"] --> Controller
  Homes["Node homes prepared by xian-cli"] --> Hosts["Linux hosts"]
  Controller -->|verify, then deploy| Hosts
  Hosts --> Network["Private peer network"]
```

A deployment needs a private peer network and an approved image and release
manifest. The controller checks the Cosign signature and requires three of five
[offline SLH-DSA approvals](roles/xian_malachite/README.md#offline-release-approval)
before it pulls or runs a release.

Docker Compose is the default. For rootless Podman with systemd Quadlet,
set `xian_container_runtime: podman` in the private inventory before
[bootstrapping a fresh host](docs/OPERATIONS.md#rootless-podman).

## Quick Start

Run Ansible under Python 3.14 on the controller. Prepare a home for each
node and install Python 3.14 on the [Ubuntu or Debian hosts](docs/OPERATIONS.md#docker).
The host helpers use `/usr/bin/python3.14`. For another installation, set
`xian_malachite_profile_python` to its absolute path in the inventory.
Keep the distribution's system Python in place for Ansible modules.
Follow the [runtime guide](roles/xian_malachite/README.md) to:

1. prepare each node home and install it privately
2. pin the image digest and the signed release manifest
3. fill in a private copy of the [example inventory](inventories/README.md)
4. set up the trust inputs on the controller: provision the verifier, TUF
   bootstrap root, root digest and peer roster independently, and install
   `requirements-tuf.txt` in the Ansible environment

Then run:

```bash
ansible-playbook -i "$INVENTORY" playbooks/bootstrap.yml
ansible-playbook -i "$INVENTORY" playbooks/deploy.yml
ansible-playbook -i "$INVENTORY" playbooks/health.yml
```

Deploy the initial validator group together so it can reach quorum. Keep the
trusted metadata database across upgrades and root rotations.

## Operations

| Playbook | Purpose |
| --- | --- |
| `bootstrap.yml` | install the selected engine and the hardening baseline |
| `verify.yml` | check the approved release and prepared identities without starting a service |
| `deploy.yml` | start the initial validator group together |
| `health.yml`, `status.yml`, `smoke.yml` | check the chain, peers, synchronization and stores |
| `upgrade.yml` | apply a newly approved image one host at a time |
| `restart.yml` | restart one host at a time |
| `peer-roster.yml` | stage and activate a [reviewed peer change](docs/PEER_ROSTER.md) on one target |
| `stop.yml` | stop the selected services and keep their homes |

Upgrades and restarts check RPC, and that the application and consensus stores
agree, before they move on to the next host. Readiness and, on indexers, BDS
must reach at least the height observed by the preceding status request.
The checks reject malformed block heights, ambiguous sync flags and RPC
errors. An indexer must also report zero height lag.

The integrated runtime is the default. The
[Python-free validator](roles/xian_malachite/README.md#python-free-validator) is
opt-in and needs its own approved release, a freshly prepared home and an
initialization step before `deploy.yml`.

## Principles

- **Deploy the reviewed digest.** The image pin and the release manifest hash
  belong in the private controller inventory.
- **Identities are prepared separately.** Preserve validator keys, signing
  journals and consensus WALs together. Keep the LMDB directory, data and
  lock files directly inside the prepared home. For an indexer, restore
  the complete credential directory in place. Symlinks fail verification.
- **Private by default.** Bind the peer transport to a private interface. Expose
  RPC through an explicitly configured proxy when remote access is needed.
- **Recovery is its own operation.** Restoring a certified snapshot or replaying
  certified history bootstraps a prepared replica home; it is not part of a
  deployment.

## Key Directories

- `playbooks/` — host bootstrap and node lifecycle entrypoints
- `roles/xian_malachite/` — verifies homes, images and validator clocks, and
  manages Compose or rootless Quadlet services
- `roles/host_hardening/`, `roles/docker_host/`, `roles/podman_host/` — host baseline and engine setup
- `inventories/` — the example inventory with the required host bindings
- `scripts/` — peer roster helper
- `tests/` — deployment behavior on fixture homes
- `docs/` — operations, peer changes, secrets, architecture and backlog

## Validation

```bash
make lint
make validate
```

`make validate` checks playbook syntax and deployment behavior with fixture homes.
Validate the real host configuration and networking against the target inventory
before you bring up validators.

## Related Docs

- [AGENTS.md](AGENTS.md) — guidance for AI agents and contributors
- [roles/xian_malachite/README.md](roles/xian_malachite/README.md) — the runtime guide
- [roles/xian_malachite/PROFILES.md](roles/xian_malachite/PROFILES.md) — deployment profiles
- [playbooks/README.md](playbooks/README.md) — what each playbook does
- [docs/OPERATIONS.md](docs/OPERATIONS.md) — host hardening and maintenance
- [docs/PEER_ROSTER.md](docs/PEER_ROSTER.md) — reviewed peer changes
- [docs/SECRETS.md](docs/SECRETS.md) — handling keys and secrets
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — components and dependency direction
- [docs/BACKLOG.md](docs/BACKLOG.md) — open work and follow-ups

## License

MIT, see [LICENSE](LICENSE).
