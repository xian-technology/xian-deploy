# Operations

Copy the [example inventory](../inventories/malachite/hosts.yml) to a private
location. Follow the [runtime guide](../roles/xian_malachite/README.md) to
prepare each home, verify the release and configure the host bindings.
Keep [secrets](SECRETS.md) separate from the inventory.

## Host Bootstrap Hardening

`playbooks/bootstrap.yml` runs `host_hardening` before `docker_host`.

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

## Lifecycle

Start the initial validator group together. After deployment, run
`playbooks/health.yml` against the same inventory. Use `playbooks/restart.yml`
for a rolling restart and `playbooks/upgrade.yml` for a new approved digest.
Both check readiness before moving to the next host.

## Recovery

Follow [replica recovery](../roles/xian_malachite/README.md#replica-recovery)
for certified state snapshots and history replay. Application exports from
`xian-state-snapshot` lack consensus history and cannot bootstrap a replica.
