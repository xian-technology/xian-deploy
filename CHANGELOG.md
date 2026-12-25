# Changelog

The headings set the next version, see the
[changelog rules](https://github.com/xian-technology/xian-meta/blob/main/docs/REPO_CONVENTIONS.md#changelog).
Earlier releases are on [GitHub](https://github.com/xian-technology/xian-deploy/releases).

## Unreleased

### Fixed

- `upgrade.yml` and `deploy.yml` replace the node container when only the
  approved `node.json` or `xian.toml` changed. They reported success while the
  node kept running with its old configuration.
