# Operations

Copy the [example inventory](../inventories/malachite/hosts.yml) to a private
location. Follow the [runtime guide](../roles/xian_malachite/README.md) to
prepare each home, verify the release and configure the host bindings.
Keep [secrets](SECRETS.md) separate from the inventory.

## Host Bootstrap Hardening

`playbooks/bootstrap.yml` checks that [Docker](#docker) can be installed, then
runs `host_hardening` and `docker_host`.

The default hardening baseline writes `/etc/sysctl.d/90-xian-hardening.conf`
with conservative network and kernel settings. Access-affecting controls are
opt-in so a first bootstrap cannot silently lock an operator out:

- `xian_host_hardening_manage_ssh`: writes an sshd drop-in for passwordless,
  key-based access policy
- `xian_host_hardening_manage_firewall`: installs and enables UFW with explicit
  TCP allow rules
- `xian_host_hardening_manage_unattended_upgrades`: enables Debian/Ubuntu
  unattended security updates
- `xian_host_hardening_manage_fail2ban`: installs and starts fail2ban

Before enabling SSH or firewall management, confirm access with your operator
key. Set `xian_host_hardening_firewall_allowed_tcp_ports` for the site's SSH
port and the private peer ports. The default list covers SSH and consensus.
Include the relay port (TCP 26658) when managing UFW. Restrict peer traffic
to approved hosts on the private network. Keep RPC and the dashboard on
loopback. Verify effective access from both private and external networks.

## Docker

`docker_host` installs Docker Engine and Compose from Docker's own package
source. It supports Ubuntu 22.04, 24.04 and 26.04 and Debian 12 and 13, on amd64
and arm64. The key of the source is part of this repository and is only trusted
for this source.

The playbook never removes packages. It stops before it changes the host when:

- the system is not one of those above
- container packages of the distribution are installed, such as `docker.io`,
  `containerd` or `runc`. Remove them yourself. This stops running containers.
- another file in `/etc/apt` already configures Docker's source. Remove that
  entry. The role writes `/etc/apt/sources.list.d/docker.sources`.

A second run leaves an installed Docker at its version. The unattended upgrades
of the distribution do not cover Docker's source, so install Docker updates
yourself, one host at a time.

## Lifecycle

Start the initial validator group together. After deployment, run
`playbooks/health.yml` against the same inventory. Use `playbooks/restart.yml`
for a rolling restart and `playbooks/upgrade.yml` for a new approved digest.
Both check readiness before moving to the next host.

## Recovery

Follow [replica recovery](../roles/xian_malachite/README.md#replica-recovery)
for certified state snapshots and history replay. Application exports from
`xian-state-snapshot` lack consensus history and cannot bootstrap a replica.
