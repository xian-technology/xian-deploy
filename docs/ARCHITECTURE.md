# Architecture

`xian-deploy` installs signed Malachite images from `xian-stack` on Linux hosts.
`xian-cli` prepares each node home separately. The private Ansible inventory
binds a host to its prepared home, genesis checksum, peer identities, image
digest, and trusted release signature.

The [Malachite role](../roles/xian_malachite/README.md) verifies the approved
image and home, checks validator clock synchronization, and renders Docker
Compose by default or rootless Podman Quadlets on opted-in hosts. The node serves RPC on loopback. Peer traffic and optional metrics
use the declared private interface. Rolling restarts and upgrades advance
one host at a time after the application and consensus stores agree.

Bootstrap runs `host_hardening` and either `docker_host` or `podman_host`. Operators install prepared homes privately and configure
[host access](OPERATIONS.md#host-bootstrap-hardening) before deployment.
