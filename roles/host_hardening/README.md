# host_hardening

## Purpose

Applies the host-level baseline used before Docker and the Xian runtime are
installed.

## Defaults

The defaults are conservative:

- sysctl network/kernel hardening is enabled
- SSH hardening is disabled until explicitly enabled
- UFW firewall management is disabled until explicitly enabled
- unattended upgrades and fail2ban are disabled until explicitly enabled

## Notes

Enable the access-affecting controls only after confirming the host's SSH port,
operator key access, and private peer network. The node uses host networking.
Follow the [host bootstrap guide](../../docs/OPERATIONS.md#host-bootstrap-hardening)
to configure the firewall for consensus and relay traffic. Keep RPC and the
dashboard on loopback and optional metrics on the private interface.
