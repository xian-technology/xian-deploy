# Changelog

The headings set the next version, see the
[changelog rules](https://github.com/xian-technology/xian-meta/blob/main/docs/REPO_CONVENTIONS.md#changelog).
Earlier releases are on [GitHub](https://github.com/xian-technology/xian-deploy/releases).

## Unreleased

## 0.3.1 - 2027-01-01

### Fixed

- Prepared-home checks reject symlinks to the LMDB data and lock files in
  both runtimes. Restarts and upgrades also reject a symlink in place of
  the private indexer credential directory.
- Peer changes wait for a new block beyond both pre-restart observations
  and a fresh precommit on active validators. RPC errors prevent activation
  even when the response also includes a result.
- Archive health requires a first retained height of exactly 1. Boolean
  and fractional heights no longer pass as 1.
- Health checks and rolling operations wait for readiness and the optional
  indexer to reach the committed height reported by the node's status check.
  Malformed heights, ambiguous sync flags, RPC errors and inconsistent
  index lag can no longer let a rolling operation advance to the next host.
- Peer changes reject duplicate JSON keys, repeated peer IDs and connection
  counts that disagree with the peer list. An interrupted write no longer
  leaves a partial plan or staging file.

## 0.3.0 - 2026-12-28

### Breaking

- Use Python 3.14 on the Ansible controller and managed hosts. Host helpers
  default to `/usr/bin/python3.14`. Set `xian_malachite_profile_python` in
  inventory for another path. This setting also applies to peer witnesses
  and the validator clock check at startup.

### Added

- Run a node with rootless Podman and systemd Quadlets on fresh Debian 13 and
  Ubuntu 26.04 hosts with `xian_container_runtime: podman`. Docker Compose stays
  the default. See [Rootless Podman](docs/OPERATIONS.md#rootless-podman).

### Changed

- `status.yml`, `health.yml` and `smoke.yml` say within seconds that a node does
  not answer. They waited as long as a start may take, almost four minutes.
- `peer-roster.yml` shows why the node refused a new peer list.
- `bootstrap.yml` stops before it changes a host that already has container
  packages of the distribution, such as `docker.io`, or another entry for
  Docker's package source. Remove them first.

### Fixed

- `xian_host_hardening_manage_ssh` turns password logins off on cloud images too.
  sshd keeps the first value it reads, and `50-cloud-init.conf` of the image came
  before `90-xian-hardening.conf`. The file is now `00-xian-hardening.conf`, the
  old one is removed. A setting that sshd refuses stops the playbook before the
  file is written.
- A playbook run with the wrong `xian_container_runtime` names the runtime the
  host was deployed with.
- `bootstrap.yml` installs Docker and Compose from Docker's own package source on
  Ubuntu and Debian. It asked for a package that neither system offers and
  failed on every new host.
- `upgrade.yml` and `deploy.yml` replace the node container when only the
  approved `node.json` or `xian.toml` changed. They reported success while the
  node kept running with its old configuration.
- `peer-roster.yml` works on hosts with the native image. The new `node.json`
  belonged to root, the node could not read it, and the playbook stopped at the
  check of the candidate on every host.
