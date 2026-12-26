# Roles

## Contents

- [host_hardening/](host_hardening/README.md) — sets the sysctl baseline and offers opt-in SSH
  and firewall hardening
- `docker_host/` — installs Docker and Compose from Docker's package source and
  starts the Docker service
- `podman_host/` — installs Podman and starts a lingering user manager for `xian-node`
- [xian_malachite/](xian_malachite/README.md) — manages the node: checks the release, verifies
  the prepared home and the validator clock, renders Compose or Quadlet and checks readiness

## Notes

- `playbooks/bootstrap.yml` checks the selected engine before hardening and installation.
- Install the prepared home privately before you deploy the node.
