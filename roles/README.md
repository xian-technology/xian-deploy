# Roles

`playbooks/bootstrap.yml` runs two roles in order.

- `host_hardening/` sets the sysctl baseline and supports opt-in SSH and
  firewall hardening.
- `docker_host/` installs Docker and Compose and starts the Docker service.

The [Malachite role](xian_malachite/README.md) manages the node lifecycle.
It checks the release, verifies the prepared home and validator clock,
renders Compose, and checks runtime readiness. Install the prepared home
privately before deployment.
