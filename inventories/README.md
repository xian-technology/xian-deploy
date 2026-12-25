# Inventories

## Purpose

An example of the host list that the playbooks read. Your real inventory stays outside this
public repo.

## Contents

- [malachite/hosts.yml](malachite/hosts.yml) — example for validators and replicas

## Notes

- Copy the example into a private inventory. Fill in the shared network and the pins of the
  signed release, then set the prepared home, private peer interface and approved identities
  of each host. Replicas leave out `xian_malachite_validator_address`.
- Run the playbooks with `-i "$INVENTORY"` so Ansible uses your private file.
- The example has an invalid hostname and empty trust pins on purpose. Ansible can check its
  structure without reaching a host or choosing a release.
