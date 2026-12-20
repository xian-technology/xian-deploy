# xian-deploy

`xian-deploy` uses Ansible to run signed Malachite node images from `xian-stack`
on Linux hosts. `xian-cli` prepares each node home from an approved genesis.
Deploying a fresh chain requires a private peer network and an approved image
and release manifest. The controller checks Cosign and requires three of
five [offline SLH-DSA approvals](roles/xian_malachite/README.md#offline-release-approval)
before pulling or running a release. Provision the verifier, TUF bootstrap
root, root digest and peer roster independently. Install `requirements-tuf.txt`
in the controller's Ansible environment. Keep the trusted metadata database
across upgrades and root rotations.

## Quick Start

Follow the [native runtime guide](roles/xian_malachite/README.md) to prepare
and privately install each node home, pin the image digest and signed release
manifest, and configure the inventory. Then run:

```bash
ansible-playbook -i "$INVENTORY" playbooks/bootstrap.yml
ansible-playbook -i "$INVENTORY" playbooks/deploy.yml
ansible-playbook -i "$INVENTORY" playbooks/health.yml
```

The integrated runtime remains the default. The
[Python-free validator](roles/xian_malachite/README.md#python-free-validator)
is opt-in and needs its own approved release, freshly prepared home and
initialization step before `deploy.yml`.

Deploy the initial validator group together so it can reach quorum. Use
`playbooks/upgrade.yml` and `playbooks/restart.yml` for later rolling operations.
Each checks RPC and agreement between the application and consensus stores
before proceeding to the next host.

## Principles

- Deploy the reviewed image digest from the signed Stack release. The image
  pin and release manifest hash belong in the private controller inventory.
- Prepare consensus identities and homes separately from deployment. Preserve
  validator keys, signing journals and consensus WALs together.
- Bind the peer transport to a private interface and expose RPC through an
  explicitly configured proxy when remote access is needed.
- Treat a certified state snapshot or certified history replay as a separate
  bootstrap operation for a prepared replica home.

## Key Directories

- `playbooks/` contains the host bootstrap and native node lifecycle entrypoints.
- `roles/xian_malachite/` verifies prepared homes and trusted images, checks
  validator clocks, and renders and manages the native Compose runtime.
- [Example inventory](inventories/README.md) shows the required host bindings.
- [Operations](docs/OPERATIONS.md) covers host hardening and maintenance.

## Validation

Run these checks from the deployment repository.

```bash
make lint
make validate
```

`make validate` checks playbook syntax and deployment behavior using fixture
homes. Validate real host configuration and networking against the target
inventory before bringing up validators.

## Related Docs

- [Native deployment profiles](roles/xian_malachite/PROFILES.md)
- [Reviewed peer changes](docs/PEER_ROSTER.md)
- [Malachite runtime guide](roles/xian_malachite/README.md)
- [Operator playbooks](playbooks/README.md)
- [Repository guidelines](AGENTS.md)
- [Secrets](docs/SECRETS.md)
