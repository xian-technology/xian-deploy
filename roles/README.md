# Roles

## Contents

- [host_hardening/](host_hardening/README.md) — sets the sysctl baseline and offers opt-in SSH
  and firewall hardening
- `docker_host/` — installs Docker and Compose and starts the Docker service
- [xian_malachite/](xian_malachite/README.md) — manages the node: checks the release, verifies
  the prepared home and the validator clock, renders Compose and checks readiness

## Notes

- `playbooks/bootstrap.yml` runs `host_hardening` and `docker_host` in that order.
- Install the prepared home privately before you deploy the node.
