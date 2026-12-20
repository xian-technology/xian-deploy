# Secrets

`xian-deploy` inventories should describe topology and runtime intent. Private
keys, validator keys, RPC credentials, backup passphrases, and cloud tokens must
stay encrypted outside normal YAML files.

## Recommended Storage

Use one of these patterns:

- `ansible-vault` encrypted variable files committed to the private operations
  repository.
- `sops` encrypted YAML files committed to the private operations repository.
- Runtime injection from a secret manager in CI or an operator shell.

Do not commit plaintext `validator.key`, `network.key`, `peer-tls.key`, wallet keys,
mnemonic phrases, state snapshot passphrases, or provider access tokens.

## Inventory Shape

Keep public deployment data in normal inventory files:

- hostnames and SSH users
- prepared home paths
- deploy roots
- public peer IDs and RPC endpoints
- non-sensitive service flags

Install prepared homes privately with mode `0700` and keep key files at
`0600`. Keep the signing journal and consensus WAL with the validator home.
Follow the [release ceremony](../roles/xian_malachite/README.md#offline-release-approval)
to keep signing keys offline. The controller needs the approved public
metadata and persistent trust database.

## Operator Checks

Before pushing deployment changes:

```bash
git grep -nE '(private_key|mnemonic|seed_phrase|secret|token|password)'
```

False positives are expected, but every match should either be documentation,
an obvious placeholder, or encrypted content.
