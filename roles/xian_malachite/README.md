# Malachite Runtime

The deployment playbooks manage prepared Malachite homes on Linux hosts
with Docker Compose by default or [rootless Podman](#rootless-podman). Run them from a controller with Cosign
installed. Prepare each home with `xian node malachite prepare` and install it
privately before deployment. The default integrated image runs as root.
On standard Docker installations, install its home as root with mode 0700
and keep the key files at 0600. The [Python-free validator](#python-free-validator)
uses a separate layout and UID.
Keep `node.json`, `app/config`, the genesis and application configuration
files, `app/xian/lmdb` (including `data.mdb` and `lock.mdb`), and the
consensus store and WAL directly inside the
prepared home. The deployment check rejects symlinks on these paths because
the container can resolve them differently from the host.

Use a private peer interface on each host. Allow the approved consensus peers
to reach TCP 26656 and the approved relay peers to reach TCP 26658. The node
listens for RPC on 127.0.0.1:26657. A replica has a networking identity and runs
without a validator signing key. An optional metrics listener uses 26660 on the
same private interface.

Provision `peer-tls.key` independently with `xian-malachite peer-keygen`
and verify each remote peer ID and TLS pin before preparing the home.
Pass `--peer-tls-key` and `--peer-roster` to the CLI. Keep the approved
`node.json` bytes unchanged after preparation. Inventory pins cover the
entire configuration, including the peer roster. Changing a roster requires
reviewing and updating its digest and restarting affected nodes.

For explicit validator, RPC, archive or indexed replica deployments, see
[deployment profiles](PROFILES.md). Reviewed profiles require private
metrics. Integrated profiles also pin the application configuration.

Set these variables in the private inventory for each host.

| Variable | Value |
|---|---|
| `xian_container_runtime` | `docker` by default, or `podman` for systemd user Quadlets. |
| `xian_malachite_runtime` | `integrated` by default. Select `native` only with its matching prepared home and approved release. |
| `xian_malachite_chain_id` | Chain ID from the agreed genesis |
| `xian_malachite_genesis_sha256` | Trusted SHA-256 of the entire genesis file |
| `xian_malachite_image` | Released image reference with its `@sha256:` digest |
| `xian_malachite_release_manifest_sha256` | Trusted SHA-256 of the signed Stack release manifest |
| `xian_malachite_release_manifest` | Absolute controller path to the exact release manifest |
| `xian_malachite_release_root` | Absolute controller path to the independently trusted bootstrap root |
| `xian_malachite_release_root_sha256` | Independently verified SHA-256 of that bootstrap file |
| `xian_malachite_release_repository` | Absolute controller directory with the TUF metadata bundle |
| `xian_malachite_release_state` | Persistent controller SQLite file, one absolute path per release channel |
| `xian_malachite_release_sequence` | Approved increasing release number |
| `xian_malachite_release_expires` | Signed expiry in Unix seconds |
| `xian_malachite_peer_tls_pin` | Local transport pin printed by preparation |
| `xian_malachite_config_sha256` | Reviewed `config_sha256` from preparation |
| `xian_malachite_signer_identity` and `xian_malachite_signer_issuer` | Exact certificate identity and OIDC issuer for the trusted Stack release workflow |
| `xian_malachite_home` | Absolute remote path of the prepared home |
| `xian_malachite_private_ip` | This host's RFC 1918 peer interface |
| `xian_malachite_peer_id` | Public networking identity from preparation |
| `xian_malachite_validator_address` | Approved public consensus address on validator hosts. Omit on replicas. |
| `xian_malachite_manage_chrony` | Optional. Set to `true` to install and start Chrony on a Debian or Ubuntu validator during deploy. |
| `xian_malachite_parallel_verification` | Defaults to `true`. Set to `false` and redeploy to verify private payments serially on a CPU-constrained host. |
| `xian_malachite_dashboard` | Optional. Set to `true` to serve the dashboard and block explorer at `http://127.0.0.1:8080`. |

```bash
ansible-playbook -i "$INVENTORY" playbooks/deploy.yml
ansible-playbook -i "$INVENTORY" playbooks/status.yml
```

Deploy the initial validator group together so consensus can reach quorum.
Use `playbooks/upgrade.yml` to roll out an approved configuration or digest and
`playbooks/restart.yml` to restart the installed one. Both proceed one host at a
time, with a readiness check between hosts. Both operations verify the
installed node's writable prepared-home mount before changing the service.
Reapplying `deploy.yml` checks the same mount for an existing container.
Use `playbooks/stop.yml` for a persistent stop. Docker retains stopped
containers. Quadlet removes containers and preserves the approved binding
in a separate record. Protect the validator's private key, signing journal
and consensus WAL together. Keep the local validator journal in the mounted
home, normally at `validator.key.signing.redb`. Deployment rejects a
`signing_state` outside that volume, parent traversal, or symlinked journal
paths. A journal in the container's writable layer would be lost on upgrade.

## Rootless Podman

[Bootstrap the host](../../docs/OPERATIONS.md#rootless-podman) before installing
the prepared data. For either application runtime, install the home and its
files as `xian-node`, with mode 0700 on the home and 0600 on private files.
Use a direct absolute path such as `/srv/xian-node`, separate from the
account home and `/opt/xian-malachite`. Use letters, digits, underscores,
hyphens and internal dots in path components. The bind mount uses shared
SELinux relabeling, so dedicate this directory to the node.

The integrated image maps container root to `xian-node`. The native image
maps UID and GID 10001 to that same host account. After verifying a **fresh
native** home in step 3 below, run this initialization command from a
directory accessible to `xian-node`, such as `/`. Set `IMAGE` to the verified
digest reference and `NODE_HOME` to the installed path. Initialize only once.

```bash
sudo -u xian-node -H env XDG_RUNTIME_DIR="/run/user/$(id -u xian-node)" \
  podman run --rm --pull=never --network none --read-only --cap-drop ALL \
  --userns=keep-id:uid=10001,gid=10001 --user=10001:10001 \
  --security-opt no-new-privileges:true \
  --volume "$NODE_HOME:/var/lib/xian/malachite:rw,z" "$IMAGE" init
```

For offline maintenance use the same service account, user mapping and
mount options for the selected image. Keep the node stopped during repairs.

## Python-free validator

Use this opt-in path only for a fresh native home and a separately approved
native release. Never switch an installed home between runtimes. Approval
requires the same Cosign identity, TUF delegation, offline signatures, image
digest, sequence and expiry checks as an integrated release. An unsigned
local qualification image does not satisfy those checks.

1. Prepare each home with `xian node malachite prepare --runtime native` and
   the reviewed genesis, transport keys, peers and signing configuration.
   Include `--metrics` for an explicit `validator`, `rpc` or `archive` profile.
   Pin the emitted configuration digest and identities. For Docker install the
   home with UID and GID 10001, directory mode 0700 and private file mode
   0600. For Podman follow [rootless ownership](#rootless-podman).
   The CLI stages `genesis.json` beside `node.json` and leaves `app/` absent.
   The application socket is `/var/lib/xian/malachite/app/replay.sock`.
2. Set `xian_malachite_runtime: native` in inventory. Pin the approved
   schema 1 native release manifest and digest-qualified image. The
   controller checks the signed manifest's runtime and validator image
   designation. The role also checks the image's `io.xian.runtime=native`
   label, engine, manifest digest, user and entrypoint. Leave the dashboard,
   BDS, GraphQL and application configuration pin unset. The native image
   runs only the validator and its Rust application. Ansible still uses
   Python on the controller and managed host.
3. On the controller verify the prepared homes and acquire the approved
   image before initialization. This updates the trusted release state
   and checks the identities with the signed node binary, without starting
   the network.

   ```bash
   ansible-playbook -i "$INVENTORY" playbooks/verify.yml
   ```

4. On each host set `IMAGE` to that exact approved image with digest and
   `NODE_HOME` to its private home. Initialize once for a fresh chain or
   certified history replay. For a [certified state snapshot](#certified-state-snapshot)
   on a fresh non-signing replica, replace `init` with `init-snapshot` and
   complete the restore before deploying. Use the [Podman command](#rootless-podman)
   for Quadlet hosts. For Docker use the following command.

   ```bash
   docker run --rm --pull never --network none --read-only --cap-drop ALL \
     --security-opt no-new-privileges:true \
     --mount "type=bind,source=$NODE_HOME,target=/var/lib/xian/malachite" \
     "$IMAGE" init
   ```

5. Run `deploy.yml` from the controller. Deployment, restart and upgrade
   verify the application genesis copy and `app/replay-seed` against the
   prepared genesis and require a private `app/xian/lmdb/data.mdb`. The service
   runs with a read-only container root and a writable home. Preserve the
   entire home across upgrades, including the WAL and signing journal.

## Offline release approval

Use a reviewed checkout of this repository, OpenSSL 3.5+ with
SLH-DSA-SHA2-192s, and a Python environment with the packages in
`requirements-tuf.txt`. Install them in the controller's Ansible Python
environment with `python3 -m pip install --require-hashes -r requirements-tuf.txt`.
Preinstall the same verified packages on the signing systems.
Keep Cosign on the controller. Never install a verifier or a bootstrap
root supplied solely by the release being checked.

This profile uses [python-tuf](https://theupdateframework.readthedocs.io/)
with a local metadata source. Xian adds the `xian-slh-dsa` key type,
`slh-dsa-sha2-192s` scheme and signed `xian_role` field. Stock clients need
this adapter to understand the keys. Each key ID is SHA-256 of the canonical
TUF public key object. Signatures cover the canonical JSON signed object.
The adapter requires both OpenSSL and the independent Python SLH-DSA
implementation to accept each signature counted toward a threshold. Both
use pure SHA2-192s with an empty context and the same canonical bytes.
Provision `verify_slh.py` alongside `release_keys.py` from the trusted
deployment checkout. For each signature the adapter starts a fresh CPython
process with `-IS` and an empty environment. It passes only public inputs.
The worker disables Python's OpenSSL bindings before loading the SLH-DSA
library and checks that it uses CPython's built-in SHA-256 and SHA-512.
If those implementations or the worker are unavailable, verification fails.
OpenSSL remains required for signing and primary verification. Both checks
trust the same host and metadata parser.

Install the hash-pinned universal wheel from the requirements file on the
signing systems and controller before upgrading the verifier. Include the
wheel when staging dependencies offline. Validators running the node image
need no Python verifier installation. A signer reads one
unencrypted PKCS#8 PEM from a private regular file, rejects symlinks, and
verifies the resulting signature against the same key and bytes before
writing it to the outbox. The publisher assembles detached signatures.
Only the trusted controller verifies the chain of role authorizations and
thresholds for deployment.
Each metadata file is limited to 1 MiB. The release manifest limit is 16 MiB.

### Establish trust

1. Generate independent keys per role and custodian. Use
   `python3 roles/xian_malachite/files/release_auth.py keygen --key "$KEY"`
   on each signing system. Protect each unencrypted 0600 PEM on encrypted
   storage. Only the printed 96-digit public value leaves the signing system.
2. Collect verified public values in `policy.json`. Use a JSON object with
   one array per role below, including all nested roles. Preparation checks
   key separation across every role supplied in that file. Controllers
   rely on the pinned initial root and its authenticated successors.
3. Review the initial root and verify its signatures and exact SHA-256 on
   independent machines. Give the controller a trusted copy outside the
   release directory. Pin its absolute path and SHA-256 separately. Preserve
   that initial pin through every rotation.

| Role | Authority | Keys |
|---|---|---|
| `root` | Authorize root, targets, snapshot and timestamp keys | 3 of 5 cold keys |
| `targets` | Delegate both namespaces, without signing artifacts directly | 3 of 5 |
| `releases` | Authorize `releases/malachite/release-manifest.json` and the image digest, sequence and Unix expiry | 3 of 5 |
| `checkpoints` | Authorize `checkpoints/malachite/checkpoint.json` | 3 of 5 |
| `snapshot` | Bind exact signed targets metadata by version, length and SHA-256 | 1–5 keys |
| `timestamp` | Bind the signed snapshot with a short expiry | 1–5 keys |

Use distinct custodians within each threshold and disjoint key sets across
roles. Online roles default to threshold one. Set the optional policy field
`"thresholds": {"timestamp": 2, "snapshot": 2}` for two signatures each
with enough separate keys. For a further path delegation, add a five-key
array named `releases-native` and the policy field
`"children": {"releases": {"releases-native": "releases/malachite/*"}}`.
Prepare the parent without a manifest, publish the child with the manifest,
and include both in the snapshot. All paths are terminating and descendants
must stay within their parent's namespace.

### Prepare and sign

Run the following from the deployment repository. Create a private staging
directory and an empty signature directory for every role and version.
Use absolute paths. Choose expiry values in Unix seconds appropriate to the
role. The root typically outlives targets, and timestamp metadata should
expire first.

```bash
tool=roles/xian_malachite/files/release_auth.py
python3 "$tool" prepare --role root --policy "$POLICY" --version 1 \
  --expires "$ROOT_EXPIRY" --out "$DRAFT"
```

For each draft, independently review its signed contents before signing it.
For a release, check the exact SHA-256 digest and byte length of the reviewed
manifest, the immutable image reference, positive sequence and expiry. The
release expiry must match the signing role’s metadata expiry.
Each authorized custodian signs the identical draft offline and returns only
the detached `<keyid>.sig`. Collect those files into `$SIGNATURES` for that
draft. Assemble each envelope in a private local repository.

```bash
python3 "$tool" sign --key "$KEY" --metadata "$DRAFT" --signatures "$OUTBOX"
python3 "$tool" publish --metadata "$DRAFT" --signatures "$SIGNATURES" \
  --repository "$REPOSITORY"
```

Repeat preparation, signing and assembly in the following order. Finish
each envelope before preparing its dependents. These examples use version
one. The checkpoint role can remain dormant until a checkpoint is available.

```bash
python3 "$tool" prepare --role targets --policy "$POLICY" --version 1 \
  --expires "$TARGETS_EXPIRY" --out "$TARGETS_DRAFT"
python3 "$tool" prepare --role releases --policy "$POLICY" --version 1 \
  --expires "$EXPIRES" --image "$IMAGE" --sequence "$SEQUENCE" \
  --manifest "$MANIFEST" --out "$RELEASE_DRAFT"

# After assembling the two signed files above
python3 "$tool" prepare --role snapshot --policy "$POLICY" --version 1 \
  --include "$REPOSITORY/1.targets.json" --include "$REPOSITORY/1.releases.json" \
  --expires "$SNAPSHOT_EXPIRY" --out "$SNAPSHOT_DRAFT"

# After assembling the snapshot
python3 "$tool" prepare --role timestamp --policy "$POLICY" --version 1 \
  --include "$REPOSITORY/1.snapshot.json" --expires "$TIMESTAMP_EXPIRY" \
  --out "$TIMESTAMP_DRAFT"
```

`publish` assembles files locally. It does not certify their signatures.
Verify the complete staged set against a trusted root and independent
inventory values before distribution. Copy versioned files first, then
replace `timestamp.json` atomically. Keep all intermediate roots available.

```bash
python3 "$tool" verify --root "$ROOT" --root-sha256 "$ROOT_SHA256" \
  --repository "$REPOSITORY" --state "$STATE" --manifest "$MANIFEST" \
  --manifest-sha256 "$MANIFEST_SHA256" --image "$IMAGE" \
  --sequence "$SEQUENCE" --expires "$EXPIRES"
```

The state file is writable. Use a protected copy for prepublication testing.
For checkpoint approval, prepare `--role checkpoints --checkpoint "$CHECKPOINT"`
with its own version and expiry. Include its signed metadata in the snapshot
and renew the timestamp. Run `verify-checkpoint` with the same root, root
digest, repository, state and `--checkpoint "$CHECKPOINT"`. This checks
the exact checkpoint descriptor bytes. Independently validate the chain,
height, archive hash and consensus certificates before restoring data.

### Rotate, revoke and recover

- For any top-level key change, issue root version **N+1**. Have both the
  previous and new root quorums sign that one draft. Combine the two sets
  of signatures before assembly. An unchanged key can count once in each
  quorum. Never skip versions. Refresh metadata signed by changed keys.
- Rotate delegated keys by publishing a higher version of the parent
  delegation and a higher version of the child signed by the replacement
  quorum. Regenerate snapshot and timestamp. Keep the metadata entries for
  previously published roles in subsequent snapshots. A retired child can
  be made unreachable by removing its delegation from the parent.
- Renew timestamp metadata with a higher version before it expires. For
  changed release content or expiry, use a higher release sequence and
  increment the affected metadata versions. Retry an identical approval
  without changing its sequence. An intentional image rollback requires
  a newly approved higher sequence.
- Deploy, upgrade and restart use the persistent controller database.
  Authenticated revocations persist even when later checks fail. Protect
  the directory, database, backups and controller clock. If the state is
  lost, independently confirm the latest trusted versions before restoring
  service. If a root threshold is compromised, stop in-band rotation and
  reestablish trust independently. Direct container operations bypass this gate.
- When migrating from the previous flat approvals, keep the same SQLite
  state file to retain the release sequence floor. Replace the old pins and
  signature directory variables with the bootstrap root, root digest and
  repository. Reapprove the current release using TUF metadata. Flat
  signatures cannot authorize deployments after migration.

## Operations

### Validator clock

Malachite derives a proposed block time from the proposer's host clock.
Validators check future timestamps against their own host clocks, so clock
drift can cause otherwise valid proposals to be rejected and delay finality.
Chrony continuously synchronizes the Linux host against its configured time
sources. The container uses the host clock.

The playbook checks Chrony on validator hosts during `deploy`, `upgrade`,
`restart` and `status`. It requires synchronization to an external source and an estimated
clock error of at most 250 ms, including the remaining correction and the
source's uncertainty. This keeps routine clock error well within the
five-second future timestamp allowance in consensus. See
[Chrony tracking and clock error](https://chrony-project.org/doc/latest/chronyc.html#tracking).

For Podman validators, the role also installs a root-owned copy of
`check_clock.py` in the runtime directory. The Quadlet runs it as `xian-node`
on the host before every start, including boot and crash recovery. If that
account cannot query Chrony or the check fails, systemd retries after five
seconds. Apply the updated role with a rolling restart to cover existing
installations. Docker automatic restarts still run independently of Ansible.
Monitor synchronization continuously on both engines. A startup check cannot
detect later drift.

Use the site's Chrony service and trusted time sources. On Debian or Ubuntu,
`xian_malachite_manage_chrony: true` installs and enables the service during
deployment and waits for synchronization. Package installation fails if it
would remove another package. To switch from a different host time service,
plan that change separately. The role leaves existing Chrony source settings
in place. Check the source and uncertainty with `chronyc tracking` and check
reachability with `chronyc sources -v`.

### Dashboard

For the integrated runtime, run `deploy` after changing the optional dashboard setting. The dashboard
uses the same verified image and queries the node over loopback. Indexed event
and address histories require BDS on that node.

### Replica recovery

Run recovery operations using the same approved image while the selected
homes' node services are stopped. Use the same genesis on the source,
witness, and destination. Create the local `ARCHIVE_DIR` on each host before
running the commands. Exchange the export's `height`, `block_hash`, `app_hash`,
and `sha256` values through a separate trusted channel. Restore into a prepared
replica home before its first consensus startup. For the native image,
make the archive directory accessible to UID 10001. Use `init-snapshot`
before a full-store restore and `init` before checkpoint replay.

#### Certified state snapshot

Stop the source replica at height `HEIGHT` and choose a stopped archival
witness with a committed block at `HEIGHT + 1`. Copy the witness file to
the source's archive directory if the witness is on another host. Transfer
the exported snapshot to the destination's archive directory.

```bash
docker run --rm --network none \
  -v "$WITNESS_HOME:/var/lib/xian/malachite" \
  -v "$ARCHIVE_DIR:/checkpoint" "$IMAGE" \
  snapshot-witness --snapshot-height "$HEIGHT" --output /checkpoint/witness.bin

docker run --rm --network none \
  -v "$DONOR_HOME:/var/lib/xian/malachite" \
  -v "$ARCHIVE_DIR:/checkpoint" "$IMAGE" \
  snapshot-export --witness /checkpoint/witness.bin --output /checkpoint/state.bin

docker run --rm --network none \
  -v "$REPLICA_HOME:/var/lib/xian/malachite" \
  -v "$ARCHIVE_DIR:/checkpoint:ro" "$IMAGE" \
  snapshot-restore --archive /checkpoint/state.bin \
  --height "$HEIGHT" --block-hash "$BLOCK_HASH" --app-hash "$APP_HASH" --sha256 "$ARCHIVE_SHA256"
```

The container supplies the prepared application path. It verifies the
successor certificate and recomputes the application root offline before
installing the stores. If interrupted, retry with the same archive before
starting the replica.

#### Replay certified history

Use an archival donor to export all certified blocks. Provision the approved
state-patch bundles used by that history before replaying it.

```bash
docker run --rm --network none \
  -v "$DONOR_HOME:/var/lib/xian/malachite" \
  -v "$ARCHIVE_DIR:/checkpoint" "$IMAGE" \
  checkpoint-export --output /checkpoint/history.bin

docker run --rm --network none \
  -v "$REPLICA_HOME:/var/lib/xian/malachite" \
  -v "$ARCHIVE_DIR:/checkpoint:ro" "$IMAGE" \
  checkpoint-restore --archive /checkpoint/history.bin \
  --height "$HEIGHT" --block-hash "$BLOCK_HASH" --app-hash "$APP_HASH" --sha256 "$ARCHIVE_SHA256"
```

`checkpoint-restore` starts the replica application, verifies and replays the
certified history, and stops the application. Start the regular service after
either restore path.

#### Prune replica history

Confirm that an independent archive serves the history being removed. Run
the command with the replica's node service stopped. The container starts
the application to check the rooted evidence policy, then prunes eligible
blocks and receipts and stops the application.

```bash
docker run --rm --network none \
  -v "$REPLICA_HOME:/var/lib/xian/malachite" "$IMAGE" \
  prune-history --retain-from "$FIRST_RETAINED_HEIGHT" --archive-confirmed
```

Restart the replica after maintenance. Route requests below its retained
height to the archive.
