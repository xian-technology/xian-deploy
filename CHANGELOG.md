# Changelog

The headings set the next version, see the
[changelog rules](https://github.com/xian-technology/xian-meta/blob/main/docs/REPO_CONVENTIONS.md#changelog).
Earlier releases are on [GitHub](https://github.com/xian-technology/xian-deploy/releases).

## Unreleased

### Changed

- `bootstrap.yml` stops before it changes a host that already has container
  packages of the distribution, such as `docker.io`, or another entry for
  Docker's package source. Remove them first.

### Fixed

- `bootstrap.yml` installs Docker and Compose from Docker's own package source on
  Ubuntu and Debian. It asked for a package that neither system offers and
  failed on every new host.
- `upgrade.yml` and `deploy.yml` replace the node container when only the
  approved `node.json` or `xian.toml` changed. They reported success while the
  node kept running with its old configuration.
