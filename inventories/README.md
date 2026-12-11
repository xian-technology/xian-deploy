# Inventories

Copy [the Malachite example](malachite/hosts.yml) into a private inventory.
Fill in the shared network and signed release pins, then set the prepared
home, private peer interface and approved identities for each host. Replicas
omit `xian_malachite_validator_address`. Run the deployment playbooks with
`-i "$INVENTORY"` so Ansible uses that private inventory.

The checked-in example has an invalid hostname and empty trust pins. It lets
Ansible validate inventory structure without targeting hosts or choosing a
release. Keep real inventory and secrets out of the public repository.

`example/` contains the historical profile-based inventory fixtures used by
the archived CometBFT playbooks.
