# Operations

Copy the [example inventory](../inventories/malachite/hosts.yml) to a private
location. Follow the [runtime guide](../roles/xian_malachite/README.md) to
prepare each home, verify the release and configure the host bindings.
Keep [secrets](SECRETS.md) separate from the inventory.

## Host Bootstrap Hardening

`playbooks/bootstrap.yml` checks the prerequisites for [Docker](#docker) (default)
or [rootless Podman](#rootless-podman), then runs `host_hardening` and the selected host role.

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

## Rootless Podman

Choose a fresh Debian 13 or Ubuntu 26.04 host on amd64 or arm64 with systemd
and cgroups v2. In your private inventory set `xian_container_runtime: podman`
for that host. Keep this setting for every playbook. Never run two copies
of a validator with the same signing identity.

The host helpers need Python 3.14. Ubuntu 26.04 has a package for it, Debian 13 does
not: install it there yourself and set `xian_malachite_profile_python` to its path.

```bash
ansible-playbook -i "$INVENTORY" playbooks/bootstrap.yml
```

Bootstrap uses administrative access to install the distribution's Podman
(5.4 or newer) and rootless dependencies. Reserve the `xian-node` account
for this service. Bootstrap creates a password-locked account, checks for
65,536 subordinate UIDs and GIDs, and enables lingering so the user manager
runs at boot. If the range check fails, allocate non-overlapping ranges
in `/etc/subuid` and `/etc/subgid` before retrying.

Install the [prepared home](../roles/xian_malachite/README.md#rootless-podman)
privately for this account. Keep the same release approvals, use fully
qualified registry names with digests, and ensure the account can pull
each image. Run the normal verification, deployment and lifecycle playbooks.

Inspect the generated service and its journal on the host.

```bash
sudo -u xian-node -H env XDG_RUNTIME_DIR="/run/user/$(id -u xian-node)" \
  systemctl --user status xian-node.service
sudo journalctl _UID="$(id -u xian-node)" _SYSTEMD_USER_UNIT=xian-node.service
```

Ansible installs user Quadlets under `/etc/containers/systemd/users/<uid>/`.
The user manager starts them through `default.target`. Use the playbooks for
changes. A direct systemctl restart skips release verification. Validator
Quadlets run the host Chrony check before every start, even at boot or after
a crash. On failure systemd retries after five seconds. Check the user journal
above and run `sudo -u xian-node chronyc -n tracking`. Restore synchronization
and an estimated clock error at or below 250 ms before returning the host
to service. Update older units with the rolling restart playbook.
`stop.yml` leaves a stop marker that also blocks automatic startup.
An approved start clears it. Retain the root-owned `/opt/xian-malachite/quadlet.json`
record even while stopped. It binds the home, user, profile, service set,
image digests and unit checksums. Investigate any drift before restoring
the approved files. If a deploy, upgrade or restart ends halfway, run the same
playbook again. `status.yml` reports the unfinished run until then. Engine
changes and changes to the service set require a separately prepared deployment.

## Lifecycle

Start the initial validator group together. After deployment, run
`playbooks/health.yml` against the same inventory. Use `playbooks/restart.yml`
for a rolling restart and `playbooks/upgrade.yml` for a new approved digest.
Both check readiness before moving to the next host.

## Recovery

Follow [replica recovery](../roles/xian_malachite/README.md#replica-recovery)
for certified state snapshots and history replay. Application exports from
`xian-state-snapshot` lack consensus history and cannot bootstrap a replica.
