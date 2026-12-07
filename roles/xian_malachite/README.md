# Malachite Runtime

The `playbooks/malachite.yml` playbook manages prepared Malachite homes on
Linux hosts with Docker Compose. Run it from a controller with Cosign
installed. Prepare each home with `xian node malachite prepare` and install it
privately before deployment. The prepared home and its keys must be readable
by the container's root user. On standard Docker installations, install the
home as root with mode 0700 and keep the key files at 0600.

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
| `xian_malachite_dashboard` | Optional. Set to `true` to serve the dashboard and block explorer at `http://127.0.0.1:8080`. |

```bash
ansible-playbook -i "$INVENTORY" playbooks/malachite.yml -e xian_malachite_action=deploy
ansible-playbook -i "$INVENTORY" playbooks/malachite.yml -e xian_malachite_action=status
```

Deploy the initial validator group together so consensus can reach quorum.
Use `restart` for one-host-at-a-time restarts with a readiness check between
hosts. Use `stop` to stop the selected hosts while retaining each home. Protect
the validator's private key, signing journal and consensus WAL together.

Run `deploy` after changing the optional dashboard setting. The dashboard
uses the same verified image and queries the node over loopback. Indexed event
and address histories require BDS on that node.

Run checkpoint operations using the same approved image while the selected
home's Compose service is stopped. The exporter writes public certified
history and prints the anchor values for independent publication. Restore to a
prepared replica home before its first consensus startup.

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

Obtain restore anchors through a separate trusted channel. The restore process
starts the replica application, verifies and replays the certified history,
and then stops the application. Start the regular service after restore.
