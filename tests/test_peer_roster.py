"""Peer changes via the actual operator entry point and local temporary files."""

import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from ansible_harness import REPO_ROOT, PlaybookTestCase, load_yaml, requires_ansible, run_play

SCRIPT = Path(__file__).absolute().parents[1] / "scripts" / "peer_roster.py"


def peer(i):
    return {
        "peer_id": "12D3KooW" + str(i) * 44,
        "ip": f"10.0.0.{i}",
        "pin": str(i) * 64,
        "relay": True,
    }


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def binding(row):
    return {"peer_id": row["peer_id"], "pin": row["pin"], "relay": row["ip"] + ":26658"}


def voting_set():
    return {
        "block_height": "101",
        "total": "5",
        "validators": [
            {"address": str(i) * 40, "voting_power": "1"} for i in range(1, 6)
        ],
    }


def witness(i):
    pin = peer(i)
    address = str(i) * 40
    return {
        "genesis": "f" * 64,
        "peer": pin,
        "address": address,
        "ready": 100,
        "validators": voting_set(),
        "status": {
            "node_info": {"network": "test", "id": pin["peer_id"]},
            "validator_info": {"address": address, "voting_power": "1"},
            "signing": {
                "expected": True,
                "session_up": True,
                "last_precommit_height": 100,
            },
            "sync_info": {"latest_block_height": "100", "catching_up": False},
        },
        "connected": [peer(n)["peer_id"] for n in range(1, 6) if n != i],
        "trusted": [binding(peer(n)) for n in range(1, 6) if n != i],
    }


class PeerRosterPlaybookTest(PlaybookTestCase):
    def test_witness_requires_one_connection_per_reported_peer(self):
        observe = runpy.run_path(str(SCRIPT))["observe"]
        connection = {"node_info": {"id": peer(2)["peer_id"]}}
        data = {
            "ready": {"height": 100},
            "status": witness(1)["status"],
            "validators?per_page=100": voting_set(),
            "net_info": {"n_peers": "1", "peers": [connection]},
        }
        with patch.dict(observe.__globals__, rpc=data.__getitem__):
            self.assertEqual(observe()["connected"], [peer(2)["peer_id"]])
            data["net_info"]["n_peers"] = "2"
            with self.assertRaisesRegex(ValueError, "peer count"):
                observe()
            data["net_info"]["peers"].append(connection)
            with self.assertRaisesRegex(ValueError, "duplicate"):
                observe()

    def test_witness_cannot_report_success_with_an_rpc_error(self):
        with patch("http.client.HTTPConnection") as connection:
            rpc = runpy.run_path(str(SCRIPT))["rpc"]
            result = {"height": 100}
            for envelope in ({"result": result}, {"result": result, "error": {"code": -1}}):
                reply = io.BytesIO(json.dumps(envelope).encode())
                reply.status = 200
                connection.return_value.getresponse.return_value = reply
                if "error" in envelope:
                    with self.assertRaisesRegex(ValueError, "RPC"):
                        rpc("ready")
                else:
                    self.assertEqual(rpc("ready"), result)

    @requires_ansible
    def test_target_rpc_errors_stop_activation_even_with_a_result(self):
        [play] = load_yaml(REPO_ROOT / "playbooks/peer-roster.yml")
        checks = []
        for key in ("peer_target_ready", "peer_target_status", "peer_validators"):
            task = next(item for item in play["tasks"] if item.get("register") == key)
            for failed in (False, True):
                reply = {"result": {"height": 100}}
                if failed:
                    reply["error"] = {"code": -1}
                condition = task.get("failed_when", "false")
                checks.append({
                    "vars": {key: {"status": 200, "json": reply}},
                    "ansible.builtin.assert": {"that": [condition if failed else f"not ({condition})"]},
                })
        self.assertPlaySucceeded(run_play(self.workdir, tasks=checks, variables={}))

    @requires_ansible
    def test_restart_requires_progress_beyond_the_last_target_status(self):
        [play] = load_yaml(REPO_ROOT / "playbooks/peer-roster.yml")
        task = next(item for item in play["tasks"] if item.get("register") == "peer_result")
        before = witness(1)["status"]
        before["signing"]["last_precommit_height"] = 101
        checks = []
        for height, signed, session, error, accepted in [
            ("100", 100, True, False, False),  # status advanced after readiness
            ("101", 101, True, False, False),  # already signed before the restart
            ("102", 102, True, False, True),
            ("102", 103, True, False, True),  # precommit at the next height
            ("102", 104, True, False, False),
            ("102", 102.5, True, False, False),
            ("102", 102, "false", False, False),
            (102.5, 102, True, False, False),
            ("102", 102, True, True, False),
        ]:
            after = witness(1)["status"]
            after["sync_info"]["latest_block_height"] = height
            after["signing"].update(last_precommit_height=signed, session_up=session)
            reply = {"result": after}
            if error:
                reply["error"] = {"code": -1}
            condition = task["until"] if accepted else "not (" + task["until"] + ")"
            checks.append({
                "vars": {**task.get("vars", {}), "peer_result": {"status": 200, "json": reply}},
                "ansible.builtin.assert": {"that": [condition]},
            })
        replica = witness(1)["status"]
        replica.update(validator_info=None, signing={"mode": "replica"})
        for height, accepted in (("100", False), ("101", True)):
            after = {**replica, "sync_info": {"latest_block_height": height, "catching_up": False}}
            checks.append({
                "vars": {
                    **task.get("vars", {}),
                    "peer_target_status": {"json": {"result": replica}},
                    "peer_result": {"status": 200, "json": {"result": after}},
                },
                "ansible.builtin.assert": {
                    "that": [task["until"] if accepted else "not (" + task["until"] + ")"]
                },
            })
        self.assertPlaySucceeded(run_play(self.workdir, tasks=checks, variables={
            "peer_target_ready": {"json": {"result": {"height": "99"}}},
            "peer_target_status": {"json": {"result": before}},
        }))

    @requires_ansible
    def test_a_refused_candidate_shows_its_reason(self):
        plays = load_yaml(REPO_ROOT / "playbooks/peer-roster.yml")
        checks = [
            task for play in plays for block in play.get("tasks", [])
            for task in [block, *block.get("block", [])]
            if task.get("register") == "peer_candidate"
        ]
        self.assertEqual(len(checks), 1)
        # The check prints public identities or an error, never a secret.
        self.assertFalse(checks[0].get("no_log", False))


class PeerRosterTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve()
        self.config = self.home / "node.json"
        self.config.write_text(
            json.dumps(
                {
                    "network_key": "network.key",
                    "validator_key": "validator.key",
                    "p2p_addr": "/ip4/10.0.0.1/tcp/26656",
                    "peer_tls": {
                        "key": "peer-tls.key",
                        "peers": [
                            binding(peer(6)),
                            dict(binding(peer(2)), pin="a" * 64),
                        ],
                    },
                    "peers": [],
                    "mempool_peers": [],
                }
            )
        )
        self.old = digest(self.config)
        self.roster = [peer(n) for n in range(1, 6)]
        self.doc = self.home / "roster.json"
        self.candidate = self.home / "candidate.json"
        self.packet = {
            "chain_id": "test",
            "genesis": "f" * 64,
            "validators": voting_set(),
            "witnesses": [witness(i) for i in range(2, 6)],
            "target_ready": 100,
            "target_status": witness(1)["status"],
            "local_address": "1" * 40,
            "roster": self.roster,
        }

    def invoke(self, *args, error=None, python_options=()):
        p = subprocess.run(
            [sys.executable, *python_options, str(SCRIPT), *map(str, args)],
            text=True,
            capture_output=True,
            input=json.dumps(self.packet),
        )
        if error is not None:
            self.assertNotEqual(p.returncode, 0)
            self.assertIn(error, p.stderr)
            return
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def plan(self, error=None, **options):
        self.doc.write_text(json.dumps(self.roster))
        return self.invoke(
            "plan",
            "--config",
            self.config,
            "--peer-id",
            peer(1)["peer_id"],
            "--pin",
            peer(1)["pin"],
            "--roster",
            self.doc,
            "--output",
            self.candidate,
            error=error,
            **options,
        )

    def change(self, action, error=None):
        self.packet.update(
            previous=self.old,
            approved=digest(self.candidate),
            peer_id=peer(1)["peer_id"],
            pin=peer(1)["pin"],
        )
        return self.invoke(action, "--home", self.home, error=error)

    def test_onboard_revoke_and_rotate_exact_reviewed_bytes(self):
        self.roster[-1]["relay"] = False
        result = self.plan()
        self.assertEqual(result["previous"], self.old)
        self.assertEqual(result["approved"], digest(self.candidate))
        self.assertEqual(result["removed"], [peer(6)["peer_id"]])
        self.assertEqual(result["rotated"], [peer(2)["peer_id"]])
        self.assertEqual(result["added"], [peer(i)["peer_id"] for i in (3, 4, 5)])
        self.change("stage")
        self.assertEqual(digest(self.config), self.old)
        self.change("activate")
        self.assertEqual(self.config.read_bytes(), self.candidate.read_bytes())
        doc = json.loads(self.config.read_text())
        self.assertEqual(doc["validator_key"], "validator.key")
        self.assertEqual(doc["peer_tls"]["key"], "peer-tls.key")
        self.assertEqual(len(doc["peers"]), 4)
        self.assertNotIn(peer(5)["ip"] + ":26658", doc["mempool_peers"])
        self.assertNotIn("relay", doc["peer_tls"]["peers"][-1])
        self.assertNotIn(peer(6)["peer_id"], self.config.read_text())
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)

    def test_short_write_leaves_the_plan_retryable_and_never_clobbers_a_review(self):
        # Restrict only the child process that writes the plan.
        limited = (
            "import resource, runpy, sys; "
            "resource.setrlimit(resource.RLIMIT_FSIZE, (64, 64)); "
            "sys.argv.pop(0); runpy.run_path(sys.argv[0], run_name='__main__')"
        )
        self.plan("File too large", python_options=["-c", limited])
        self.assertFalse(self.candidate.exists())
        approved = self.plan()["approved"]
        self.roster[-1]["relay"] = False
        self.plan("File exists")
        self.assertEqual(digest(self.candidate), approved)
        self.assertEqual(digest(self.config), self.old)

    def test_failed_stage_keeps_previous_review_and_cleans_temporary_files(self):
        self.plan()
        self.change("stage")
        staged = self.home / "node.peers.next.json"
        before = set(self.home.iterdir())
        change = runpy.run_path(str(SCRIPT))["change"]
        with patch("os.replace", side_effect=OSError("storage full")):
            with self.assertRaisesRegex(OSError, "storage full"):
                change(self.home, "stage", self.packet)
        self.assertEqual(set(self.home.iterdir()), before)
        self.assertEqual(digest(staged), digest(self.candidate))
        self.assertEqual(digest(self.config), self.old)

    def test_plan_rejects_duplicate_configuration_keys(self):
        self.config.write_text('{"network_key":"other.key",' + self.config.read_text()[1:])
        self.plan("duplicate")
        self.assertFalse(self.candidate.exists())

    def test_only_a_list_of_distinct_peer_ids_can_attest_connectivity(self):
        self.plan()
        self.change("stage")
        observer = self.packet["witnesses"][0]
        peers = observer["connected"]
        for malformed in (",".join(peers), [*peers, ""], [*peers, 1], [*peers, peers[-1]]):
            with self.subTest(malformed=malformed):
                observer["connected"] = malformed
                self.change("activate", "connected")
        self.assertEqual(digest(self.config), self.old)

    def test_new_file_keeps_the_owner_of_the_config_it_replaces(self):
        # The native node runs as UID 10001 and reads files that root writes here.
        # Only root may give a file away, any user may pick among the own groups.
        shared = self.config.parent.stat().st_gid
        group = next((g for g in os.getgroups() if g != shared), None)
        if group is None:
            self.skipTest("needs a second group")
        os.chown(self.config, -1, group)
        self.plan()
        self.change("stage")
        staged = self.config.with_name("node.peers.next.json").stat()
        self.assertEqual((staged.st_gid, staged.st_mode & 0o777), (group, 0o600))
        self.change("activate")
        self.assertEqual(self.config.stat().st_gid, group)

    def test_reject_duplicate_and_unapproved_bindings(self):
        for key in ["ip", "peer_id", "pin"]:
            with self.subTest(key=key):
                self.roster[-1][key] = peer(1)[key]
                self.plan("duplicate")
                self.roster[-1] = peer(5)
        self.roster[-1]["ip"] = "8.8.8.8"
        self.plan("private")
        self.roster[-1] = peer(5)
        self.roster[0]["pin"] = "b" * 64
        self.plan("local")

    def test_no_digest_drift_or_symlink(self):
        self.plan()
        self.roster[2]["pin"] = "d" * 64
        self.change("stage", "approved")
        self.roster[2] = peer(3)
        self.change("stage")
        self.config.write_text(self.config.read_text() + " ")
        self.change("activate", "previous")
        self.config.unlink()
        self.config.symlink_to(self.candidate)
        self.change("activate", "symlink")

    def test_quorum_requires_strictly_more_than_two_thirds_by_power(self):
        self.plan()
        self.packet["target_status"]["validator_info"]["voting_power"] = "2"
        for node in [self.packet, *self.packet["witnesses"]]:
            node["validators"]["validators"][0]["voting_power"] = "2"
        self.change("stage")
        self.change("activate", "quorum")
        self.packet["target_status"]["validator_info"]["voting_power"] = "1"
        for node in [self.packet, *self.packet["witnesses"]]:
            node["validators"]["validators"][0]["voting_power"] = "1"
        self.packet["witnesses"].pop()  # another peer isolated for rotation
        self.change("activate", "quorum")
        self.assertEqual(digest(self.config), self.old)

    def test_invalid_quorum_data_cannot_count(self):
        self.plan()
        self.change("stage")
        for field, value, error in [
            ("address", "1" * 40, "target"),
            ("genesis", "0" * 64, "genesis"),
            ("peer", dict(peer(2), pin="b" * 64), "roster"),
            ("trusted", [], "trust"),
            ("ready", 90, "stale"),
            ("connected", [], "connected"),
            ("ready", True, "height"),
        ]:
            with self.subTest(field=field):
                self.packet["witnesses"][0] = dict(witness(2), **{field: value})
                self.change("activate", error)
        self.packet["witnesses"][0] = witness(2)
        self.packet["witnesses"][0]["status"]["signing"]["last_precommit_height"] = 0
        self.change("activate", "signing")
        self.packet["witnesses"][0] = witness(3)
        self.change("activate", "duplicate")
        self.packet["validators"]["total"] = "6"
        self.change("activate", "truncated")

    def test_target_identity_and_readiness_must_precede_activation(self):
        self.plan()
        self.change("stage")
        for ready in [None, True, 0, 85, 100.1]:
            with self.subTest(ready=ready):
                self.packet["target_ready"] = ready
                self.change("activate", "height")
        self.packet["target_ready"] = 100
        self.packet["target_status"]["node_info"]["id"] = peer(2)["peer_id"]
        self.change("activate", "wrong chain or peer")
        self.assertEqual(digest(self.config), self.old)

    def test_staged_bytes_and_refused_stale_approval(self):
        self.plan()
        self.change("stage")
        (self.home / "node.peers.next.json").write_text("{}")
        self.change("activate", "staged bytes")
        self.assertEqual(digest(self.config), self.old)

    def test_guard_rejects_missing_role_and_conflicting_power(self):
        self.plan()
        self.change("stage")
        self.packet["target_status"]["validator_info"] = None
        self.change("activate", "active validator")
        self.packet["target_status"] = witness(1)["status"]
        self.packet["witnesses"][0]["status"]["validator_info"]["voting_power"] = "9000"
        self.change("activate", "power")
        self.packet["witnesses"][0] = witness(2)
        self.packet["witnesses"][0]["validators"]["validators"][3]["voting_power"] = (
            "12"
        )
        self.change("activate", "power")
