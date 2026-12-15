# Malachite Runtime

The deployment playbooks manage prepared Malachite homes on Linux hosts
with Docker Compose. Run them from a controller with Cosign
installed. Prepare each home with `xian node malachite prepare` and install it
privately before deployment. The prepared home and its keys must be readable
by the container's root user. On standard Docker installations, install the
home as root with mode 0700 and keep the key files at 0600.
Keep `node.json`, `app/config`, the genesis and application configuration
files, `app/xian`, and the consensus store and WAL directly inside the
prepared home. The deployment check rejects symlinks on these paths because
the container can resolve them differently from the host.

Use a private peer interface on each host. Allow the approved consensus peers
to reach TCP 26656 and the approved relay peers to reach TCP 26658. The node
listens for RPC on 127.0.0.1:26657. A replica has a networking identity and runs
without a validator signing key. An optional metrics listener uses 26660 on the
same private interface.

Set these variables in the private inventory for each host.

| Variable | Value |
|---|---|
| `xian_malachite_chain_id` | Chain ID from the agreed genesis |
| `xian_malachite_genesis_sha256` | Trusted SHA-256 of the entire genesis file |
| `xian_malachite_image` | Released image reference with its `@sha256:` digest |
| `xian_malachite_release_manifest_sha256` | Trusted SHA-256 of the signed Stack release manifest |
| `xian_malachite_signer_identity` and `xian_malachite_signer_issuer` | Exact certificate identity and OIDC issuer for the trusted Stack release workflow |
| `xian_malachite_home` | Absolute remote path of the prepared home |
| `xian_malachite_private_ip` | This host's RFC 1918 peer interface |
| `xian_malachite_peer_id` | Public networking identity from preparation |
| `xian_malachite_validator_address` | Approved public consensus address on validator hosts. Omit on replicas. |
| `xian_malachite_manage_chrony` | Optional. Set to `true` to install and start Chrony on a Debian or Ubuntu validator during deploy. |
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
Use `playbooks/stop.yml` to retain the containers and their home binding while
the services are stopped. Docker keeps intentionally stopped services down
across daemon restarts. Protect the validator's private key, signing journal
and consensus WAL together. Keep the local validator journal in the mounted
home, normally at `validator.key.signing.redb`. Deployment rejects a
`signing_state` outside that volume, parent traversal, or symlinked journal
paths. A journal in the container's writable layer would be lost on upgrade.

### Validator clock

Malachite derives a proposed block time from the proposer's host clock.
Validators check future timestamps against their own host clocks, so clock
drift can cause otherwise valid proposals to be rejected and delay finality.
Chrony continuously synchronizes the Linux host against its configured time
sources. The container uses the host clock.

The playbook checks Chrony on validator hosts during `deploy`, `restart`, and
`status`. It requires synchronization to an external source and an estimated
clock error of at most 250 ms, including the remaining correction and the
source's uncertainty. This keeps routine clock error well within the
five-second future timestamp allowance in consensus. Deployment and rolling
restart check the host before starting the container. Docker's automatic restart policy runs independently
of the playbook, so monitor host synchronization while validators run.
[Chrony tracking and clock error](https://chrony-project.org/doc/latest/chronyc.html#tracking).

Use the site's Chrony service and trusted time sources. On Debian or Ubuntu,
`xian_malachite_manage_chrony: true` installs and enables the service during
deployment and waits for synchronization. Package installation fails if it
would remove another package. To switch from a different host time service,
plan that change separately. The role leaves existing Chrony source settings
in place. Check the source and uncertainty with `chronyc tracking` and check
reachability with `chronyc sources -v`.

### Dashboard

Run `deploy` after changing the optional dashboard setting. The dashboard
uses the same verified image and queries the node over loopback. Indexed event
and address histories require BDS on that node.

### Replica recovery

Run recovery operations using the same approved image while the selected
homes' Compose services are stopped. Use the same genesis on the source,
witness, and destination. Create the local `ARCHIVE_DIR` on each host before
running the commands. Exchange the export's `height`, `block_hash`, `app_hash`,
and `sha256` values through a separate trusted channel. Restore into a prepared
replica home before its first consensus startup.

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
the command with the replica's Compose service stopped. The container starts
the application to check the rooted evidence policy, then prunes eligible
blocks and receipts and stops the application.

```bash
docker run --rm --network none \
  -v "$REPLICA_HOME:/var/lib/xian/malachite" "$IMAGE" \
  prune-history --retain-from "$FIRST_RETAINED_HEIGHT" --archive-confirmed
```

Restart the replica after maintenance. Route requests below its retained
height to the archive.
