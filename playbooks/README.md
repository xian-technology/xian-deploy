# Playbooks

## Purpose

The commands that prepare hosts and run nodes. Prepare and privately install a node home, then follow the
[Malachite runtime guide](../roles/xian_malachite/README.md) to set the
trusted release and network pins for each host.

## Contents

- `bootstrap.yml` prepares Ubuntu and Debian hosts and installs Docker by default or [rootless Podman](../docs/OPERATIONS.md#rootless-podman).
- `verify.yml` checks the approved release and prepared identities before
  application initialization. It pulls the verified image without starting
  a service.
- `deploy.yml` starts the initial validator group together.
- `health.yml`, `status.yml`, and `smoke.yml` check the chain, peer identity,
  synchronization, and readiness of the application and consensus stores.
- `upgrade.yml` validates and applies a newly approved image one host at a time.
- `restart.yml` restarts one host at a time after verifying the installed image
  and prepared-home mount.
- `peer-roster.yml` stages and activates a [reviewed peer change](../docs/PEER_ROSTER.md)
  on one target while checking the remaining voting power.
- `stop.yml` stops the selected services and keeps the prepared homes.

## Notes

`malachite.yml` and `tasks/` implement these lifecycle operations. For certified snapshots,
replay, and pruning, use the commands in the runtime guide.
