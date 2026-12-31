"""Plan full-mesh peer configuration. Stage and activate via peer-roster.yml only."""

import argparse
import fcntl
import hashlib
from http.client import HTTPConnection
import ipaddress
import json
import os
from pathlib import Path
import re
import sys
import tempfile


PRIVATE = tuple(
    map(ipaddress.ip_network, ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"])
)
STAGED = "node.peers.next.json"
MAX_LAG = 8


def require(condition, message):
    if not condition:
        raise ValueError(message)


def parse(raw):
    def fields(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "duplicate JSON key")
        return obj

    return json.loads(raw, object_pairs_hook=fields)


def unique(rows, key):
    result = {row[key]: row for row in rows}
    require(len(result) == len(rows), f"duplicate {key}")
    return result


def validated(roster):
    require(
        isinstance(roster, list) and 2 <= len(roster) <= 257, "expected 2–257 peers"
    )
    for row in roster:
        require(
            set(row) == {"peer_id", "pin", "ip", "relay"},
            "expected peer_id, pin, ip, relay",
        )
        require(
            re.fullmatch("12D3KooW[1-9A-HJ-NP-Za-km-z]{44}", row["peer_id"]),
            "invalid peer ID",
        )
        require(re.fullmatch("[a-f0-9]{64}", row["pin"]), "invalid TLS pin")
        require(type(row["relay"]) is bool, "relay must be boolean")
        address = ipaddress.IPv4Address(str(row["ip"]))
        require(any(address in network for network in PRIVATE), "expected private IPv4")
    unique(roster, "ip")
    unique(roster, "pin")
    return unique(roster, "peer_id")


def render(current, roster, peer_id, pin):
    peers = validated(roster)
    local = peers.pop(peer_id, None)
    require(
        local and local["pin"] == pin, "local identity differs from approved roster"
    )
    require(current["p2p_addr"] == f"/ip4/{local['ip']}/tcp/26656", "local IP mismatch")
    destinations, relays, bindings = [], [], []
    for key, peer in sorted(peers.items()):
        destinations.append(f"/ip4/{peer['ip']}/tcp/26656/p2p/{key}")
        binding = {"peer_id": key, "pin": peer["pin"]}
        if local["relay"] and peer["relay"]:
            binding["relay"] = f"{peer['ip']}:26658"
            relays.append(binding["relay"])
        bindings.append(binding)
    candidate = dict(
        current,
        peers=destinations,
        mempool_peers=relays,
        peer_tls=dict(current["peer_tls"], peers=bindings),
    )
    return (json.dumps(candidate, indent=2, allow_nan=False) + "\n").encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def plan(args):
    raw = args.config.read_bytes()
    current = parse(raw)
    candidate = render(
        current, parse(args.roster.read_bytes()), args.peer_id, args.pin
    )
    previous = unique(current["peer_tls"]["peers"], "peer_id")
    desired = unique(json.loads(candidate)["peer_tls"]["peers"], "peer_id")
    retained = previous.keys() & desired.keys()
    publish(args.output, candidate)
    return {
        "previous": sha(raw),
        "approved": sha(candidate),
        "removed": sorted(previous.keys() - desired.keys()),
        "added": sorted(desired.keys() - previous.keys()),
        "rotated": sorted(
            key for key in retained if previous[key]["pin"] != desired[key]["pin"]
        ),
    }


def positive(value):
    require(
        type(value) in (str, int) and re.fullmatch("[1-9][0-9]*", str(value)),
        "expected positive height or power",
    )
    return int(value)


def recent(status, ready, head, chain, peer_id):
    node = status["node_info"]
    sync = status["sync_info"]
    require(node["network"] == chain and node["id"] == peer_id, "wrong chain or peer")
    heights = [positive(ready), positive(sync["latest_block_height"])]
    require(
        sync["catching_up"] is False and all(abs(head - h) <= MAX_LAG for h in heights),
        "stale or syncing height",
    )
    return heights[1]


def check_membership(status, address, power):
    info = status["validator_info"]
    if address not in power:
        require(info is None, "unexpected active validator")
        return
    require(info and info["address"] == address, "missing active validator")
    require(
        positive(info["voting_power"]) == power[address], "validator power mismatch"
    )


def check_target(packet, head, power):
    status = packet["target_status"]
    recent(status, packet["target_ready"], head, packet["chain_id"], packet["peer_id"])
    check_membership(status, packet["local_address"], power)


def check_status(packet, witness, head, power):
    status = witness["status"]
    height = recent(
        status, witness["ready"], head, packet["chain_id"], witness["peer"]["peer_id"]
    )
    require(
        validator_power(witness["validators"]) == power,
        "conflicting validator power sets",
    )
    require(
        abs(positive(witness["validators"]["block_height"]) - 1 - head) <= MAX_LAG,
        "stale validator set",
    )
    check_membership(status, witness["address"], power)
    signing = status["signing"]
    signed = signing["last_precommit_height"]
    require(
        signing["expected"] is True and signing["session_up"] is True,
        "signer unavailable",
    )
    require(
        type(signed) is int
        and max(0, head - MAX_LAG) <= signed <= height + 1
        and signed > 0,
        "no recent signing",
    )


def connections(ids):
    require(
        isinstance(ids, list) and all(isinstance(item, str) and item for item in ids),
        "expected connected peer IDs",
    )
    result = set(ids)
    require(len(result) == len(ids), "duplicate connected peer")
    return result


def check_trust(packet, witness, peers):
    peer = witness["peer"]
    require(witness["genesis"] == packet["genesis"], "different genesis")
    require(witness["address"] != packet["local_address"], "target cannot witness")
    require(peer["peer_id"] != packet["peer_id"], "target cannot witness")
    approved = peers.get(peer["peer_id"])
    require(
        approved and all(peer[k] == approved[k] for k in ("pin", "ip")),
        "witness differs from roster",
    )
    trusted = unique(witness["trusted"], "peer_id")
    connected = connections(witness["connected"])
    for other in packet["witnesses"]:
        remote = other["peer"]
        if remote != peer:
            require(
                trusted.get(remote["peer_id"], {}).get("pin") == remote["pin"],
                "quorum peers lack reciprocal trust",
            )
            require(
                remote["peer_id"] in connected,
                "quorum peers are not connected",
            )


def validator_power(response):
    validators = unique(response["validators"], "address")
    require(len(validators) == positive(response["total"]), "truncated validator set")
    return {key: positive(value["voting_power"]) for key, value in validators.items()}


def check_quorum(packet):
    roster = validated(packet["roster"])
    response = packet["validators"]
    head = positive(response["block_height"]) - 1
    power = validator_power(response)
    check_target(packet, head, power)
    voters = unique(packet["witnesses"], "address")
    unique([w["peer"] for w in voters.values()], "peer_id")
    for witness in voters.values():
        check_trust(packet, witness, roster)
        check_status(packet, witness, head, power)
    available = sum(power[key] for key in voters)
    require(
        available * 3 > sum(power.values()) * 2, "no independent voting power quorum"
    )


def publish(destination, candidate, owner=None):
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        staged = Path(directory) / destination.name
        handle = os.open(staged, os.O_EXCL | os.O_WRONLY | os.O_CREAT, 0o600)
        with os.fdopen(handle, "wb") as stream:
            stream.write(candidate)
            if owner is not None:
                # The node reads a root-staged file under its own account.
                os.fchown(stream.fileno(), owner.st_uid, owner.st_gid)
            stream.flush()
            os.fsync(stream.fileno())
        if owner is None:
            os.link(staged, destination)  # Never replace an existing review.
        else:
            os.replace(staged, destination)


def change(home, action, packet):
    require(
        home.is_absolute() and home == home.resolve(),
        "home must be absolute without symlink",
    )
    directory = os.open(home, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        return locked_change(home, action, packet, directory)
    finally:
        os.close(directory)


def locked_change(home, action, packet, directory):
    current = home / "node.json"
    staged = home / STAGED
    require(not current.is_symlink() and not staged.is_symlink(), "refuse symlink")
    raw = current.read_bytes()
    require(sha(raw) == packet["previous"], "previous config digest mismatch")
    candidate = render(
        parse(raw), packet["roster"], packet["peer_id"], packet["pin"]
    )
    require(sha(candidate) == packet["approved"], "approved roster digest mismatch")
    if action == "stage":
        publish(staged, candidate, current.stat())
    else:
        check_quorum(packet)
        require(staged.read_bytes() == candidate, "staged bytes changed")
        os.replace(staged, current)
    os.fsync(directory)
    return {"config_sha256": sha(candidate), "action": action}


def rpc(method):
    connection = HTTPConnection("127.0.0.1", 26657, timeout=2)
    try:
        connection.request("GET", "/" + method)
        response = connection.getresponse()
        require(response.status == 200, "witness RPC unavailable")
        reply = parse(response.read())
        require("error" not in reply, "witness RPC reported an error")
        return reply["result"]
    finally:
        connection.close()


def observe():
    # Keep RPC reads on the validator's loopback in a single delegated task.
    observation = {
        "ready": rpc("ready")["height"],
        "status": rpc("status"),
        "validators": rpc("validators?per_page=100"),
    }
    network = rpc("net_info")
    ids = [peer["node_info"]["id"] for peer in network["peers"]]
    require(network["n_peers"] == str(len(connections(ids))), "inconsistent peer count")
    return dict(observation, connected=ids)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("observe")
    planner = commands.add_parser("plan")
    for option in ("config", "roster", "output"):
        planner.add_argument("--" + option, type=Path, required=True)
    planner.add_argument("--peer-id", required=True)
    planner.add_argument("--pin", required=True)
    for name in ("stage", "activate"):
        commands.add_parser(name).add_argument("--home", required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.action == "plan":
            report = plan(args)
        elif args.action == "observe":
            report = observe()
        else:
            report = change(args.home, args.action, parse(sys.stdin.read()))
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
