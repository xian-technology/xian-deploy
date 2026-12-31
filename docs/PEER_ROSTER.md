# Reviewed Malachite peer changes

Use this workflow for an established private network with working local RPC,
signing telemetry and an independently operated voting quorum. It changes the
**remote** bindings in one prepared home at a time. It never writes network,
transport or signing keys. Voting membership remains a separate governance
operation. The target needs a healthy installation of the approved release.

## Review a candidate

Obtain the private interface, libp2p peer ID and peer TLS pin for each node
from its operator. Verify the values independently against the public output
of `xian-malachite --config /path/to/node.json check-config`. Include the
target itself in a private JSON array. Each entry has these fields.

| Field | Value |
| --- | --- |
| `peer_id` | Native Ed25519 networking peer ID |
| `pin` | Lowercase 64-character hexadecimal peer TLS pin |
| `ip` | Unique RFC 1918 IPv4 address |
| `relay` | JSON boolean allowing transaction relay with other willing peers |

For each target, obtain its current public `node.json` over an authenticated
channel. Keep the roster and inventory private. On the controller, run

```bash
python3 scripts/peer_roster.py plan --config ./node.json \
  --roster ./roster.json --peer-id "$ID" --pin "$PIN" --output ./candidate.json
diff -u ./node.json ./candidate.json
```

This produces a complete mesh of consensus connections on port 26656.
When both nodes permit relay, the planner also sets port 26658. It replaces
all remote TLS bindings and outbound destinations. Review the entire diff,
including address and relay changes. Use this planner only if full mesh is
appropriate. An omitted identity loses access upon restart. The native
binary performs the final identity and key checks.

The `previous` digest must match the existing `xian_malachite_config_sha256`.
Have an independent operator approve the exact proposed bytes and confirm
the reported `approved` digest. The printed field is a proposed digest and
confers no authority. Add these variables to the target in the private
inventory while retaining the current config approval.

```yaml
xian_peer_roster: /absolute/controller/path/to/roster.json
xian_peer_next_sha256: "<independently approved candidate SHA-256>"
xian_peer_quorum_hosts: [validator2, validator3, validator4, validator5]
```

## Roll one host

Freeze membership and other restarts for the maintenance window. Use one
controller and one rollout at a time. Select independently reachable
validator inventory hosts other than the target. Exclude every offline,
quarantined, rotating or revoked identity. The controller must be able to
delegate reads to each selected host. RPC remains private on loopback.

```bash
ansible-playbook -i "$INVENTORY" playbooks/peer-roster.yml --limit "$TARGET"
```

The playbook checks the old home, trusted image and running container
binding. It renders a private sibling file `node.peers.next.json` and checks
it against the independently approved digest and the same native binary.
It queries the target and witnesses for readiness and the complete current
validator set. Every witness must have the approved chain, genesis, identity,
recent precommit, active signer session and mutual trust and live connections
with the other witnesses. The observations must be within eight heights of
the target. A truncated set (over 100 validators), stale observation, changed
membership or mismatched voting power halts the operation. A slow inventory
may need a smaller, faster group that still meets the threshold.

The witnesses alone must hold **strictly more than two thirds** of voting
power. In a four-validator equal-weight group, one isolated validator and
another restarting would leave only half the power online. This playbook
refuses that change. Restore independent capacity before proceeding. The
checks are observations during maintenance, not a reservation of quorum.

Immediately before installation the tool rechecks the previous digest and
the exact staged bytes. It atomically replaces only `node.json`, then uses the
standard release, clock, mount and restart checks. It waits for the same peer
and validator identity to report a height beyond both the readiness and
status readings taken before activation. An active validator must also report
a newer precommit than the one observed before restart. Confirm the new
connections in `/net_info` and compare the head
with trusted operators. Move the reviewed digest to
`xian_malachite_config_sha256` in that host's inventory and remove its
temporary rollout variables before selecting the next target.

## Enrollment, rotation and revocation

- For a new replica, provision its distinct keys and prepared home privately.
  Include its verified binding in the candidate roster. Roll the established
  peers first. Start the new replica with the reciprocal approved bindings and
  verify catch-up before considering a validator proposal.
- For rotation, isolate the changing host before replacing its transport
  key independently. Keep its signer journal, consensus WAL and stores
  intact. Approve the new local pin and configuration. Roll the remaining
  hosts using the new binding while the old host remains isolated. Rejoin
  only with the new key and reviewed reciprocal bindings.
- For revocation, firewall the removed host immediately and omit its entry
  from every candidate. Keep isolation until all affected hosts restart.
  Address any voting membership change separately while quorum exists.

## Interrupted changes

Before activation the live file stays unchanged. Resolve the cause and
repeat the reviewed command. After activation compare the on-disk SHA-256
with both approvals. If it is the approved candidate, record it as the
current digest and rerun the same gated rollout with the same desired digest
to complete the restart on a healthy target. If the target cannot start,
stop the rollout, preserve its stores and follow the
[recovery procedure](OPERATIONS.md#recovery). Never restore keys or signing
history from an old configuration backup. If neither digest matches, isolate
and investigate the host before authorizing any subsequent action.
