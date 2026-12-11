# Architecture

`xian-deploy` installs signed Malachite images from `xian-stack` on Linux hosts.
`xian-cli` prepares each node home separately. The private Ansible inventory
binds a host to its prepared home, genesis checksum, peer identities, image
digest, and trusted release signature.

The [Malachite role](../roles/xian_malachite/README.md) verifies the approved
image and home, checks validator clock synchronization, and renders Docker
Compose. The node serves RPC on loopback. Peer traffic and optional metrics
use the declared private interface. Rolling restarts and upgrades advance
one host at a time after the application and consensus stores agree.

The host bootstrap roles (`host_hardening` and `docker_host`) prepare Docker
hosts for either generation. The [archived CometBFT playbooks](../playbooks/archive/cometbft/)
and their profile, node-home, and runtime roles serve previously released
deployments. The [archive operations](OPERATIONS.md) describe their workflow.
