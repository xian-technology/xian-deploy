"""Verify the native deploy preflight with the actual Ansible evaluator."""

import hashlib
import json
import os
import subprocess
import sys

from ansible_harness import REPO_ROOT, PlaybookTestCase, load_yaml, requires_ansible, run_play


@requires_ansible
class MalachiteDeployTest(PlaybookTestCase):
    def setUp(self):
        super().setUp()
        self.home = self.workdir / "home"
        application_config = self.home / "app" / "config"
        application_config.mkdir(parents=True)
        genesis = application_config / "genesis.json"
        genesis.write_bytes(b'{"chain_id":"rehearsal"}\n')
        (self.home / "node.json").write_text(json.dumps({
            "genesis_path": "app/config/genesis.json",
            "abci_addr": "/run/xian/malachite.sock",
            "data_dir": "consensus",
            "network_key": "network.key",
            "rpc_addr": "127.0.0.1:26657",
            "p2p_addr": "/ip4/10.0.0.2/tcp/26656",
            "mempool_addr": "10.0.0.2:26658",
        }))
        self.image = "registry.invalid/xian-node@sha256:" + "a" * 64
        self.recipe = "b" * 64
        self.binary_dir = self.workdir / "bin"
        self.binary_dir.mkdir()
        self.write_stub(
            "cosign",
            "import sys\n"
            "assert sys.argv[1:] == ['verify', '--certificate-identity', 'release-workflow', "
            f"'--certificate-oidc-issuer', 'test-issuer', {self.image!r}]\n",
        )
        self.write_stub(
            "docker",
            "import json, sys\n"
            "args = sys.argv[1:]\n"
            f"if args == ['pull', {self.image!r}]:\n"
            "    print('pulled')\n"
            f"elif args == ['image', 'inspect', {self.image!r}]:\n"
            "    print(json.dumps([{'Config': {'Labels': {"
            "'org.xian.consensus.engine': 'malachite', "
            f"'io.xian.release.manifest-sha': {self.recipe!r}"
            "}}}]))\n"
            "elif args[:4] == ['run', '--rm', '--network', 'none']:\n"
            "    assert args[-3:] == ['--config', '/var/lib/xian/malachite/node.json', 'check-config']\n"
            f"    config = json.load(open({str(self.home / 'node.json')!r}))\n"
            "    address = 'validator' if config.get('validator_key') else None\n"
            "    print(json.dumps({'chain_id': 'rehearsal', 'peer_id': 'peer', 'validator_address': address}))\n"
            "else:\n"
            "    raise SystemExit(2)\n",
        )
        self.variables = {
            "xian_malachite_action": "deploy",
            "xian_malachite_chain_id": "rehearsal",
            "xian_malachite_peer_id": "peer",
            "xian_malachite_private_ip": "10.0.0.2",
            "xian_malachite_home": str(self.home),
            "xian_malachite_image": self.image,
            "xian_malachite_genesis_sha256": hashlib.sha256(genesis.read_bytes()).hexdigest(),
            "xian_malachite_release_manifest_sha256": self.recipe,
            "xian_malachite_signer_identity": "release-workflow",
            "xian_malachite_signer_issuer": "test-issuer",
        }

    def write_stub(self, name, source):
        executable = self.binary_dir / name
        executable.write_text(f"#!{sys.executable}\n{source}")
        executable.chmod(0o700)

    def preflight(self, *, tasks_from="verify_release.yml", **overrides):
        playbook = self.workdir / "verify.yml"
        playbook.write_text(json.dumps([{
            "hosts": "localhost",
            "connection": "local",
            "gather_facts": False,
            "vars": {**self.variables, **overrides},
            "tasks": [{
                "ansible.builtin.import_role": {
                    "name": "xian_malachite",
                    "tasks_from": tasks_from,
                },
            }],
        }]))
        return subprocess.run(
            [sys.executable, "-m", "ansible.cli.playbook", "-i", "localhost,", str(playbook)],
            cwd=REPO_ROOT,
            env={
                **os.environ,
                "ANSIBLE_CONFIG": str(REPO_ROOT / "ansible.cfg"),
                "PATH": f"{self.binary_dir}{os.pathsep}{os.environ['PATH']}",
            },
            check=False,
            capture_output=True,
            text=True,
        )

    def test_accepts_signed_release_bound_to_prepared_replica(self):
        self.assertPlaySucceeded(self.preflight())

    def test_refuses_to_start_validator_without_an_external_clock_source(self):
        destination = self.home / "node.json"
        config = json.loads(destination.read_text())
        config["validator_key"] = "validator.key"
        destination.write_text(json.dumps(config))
        self.write_clock_report("7F7F0101,,10,1,0,0,0,0,0,0,0,0,64,Normal")
        runtime = self.workdir / "runtime"
        result = self.preflight(
            tasks_from="main.yml",
            xian_malachite_runtime_dir=str(runtime),
            xian_malachite_validator_address="validator",
        )
        self.assertPlayFailed(result, "external time source")
        self.assertFalse(runtime.exists())

    def test_validator_clock_counts_offset_and_source_uncertainty(self):
        self.write_clock_report("C0000201,192.0.2.1,2,1,-0.05,0,0,0,0,0,0.2,0.11,64,Normal")
        self.assertPlayFailed(
            self.preflight(tasks_from="clock.yml"), "estimated clock error 0.260 seconds"
        )

    def test_validator_clock_accepts_the_limit_and_reports_the_error(self):
        self.write_clock_report("C0000201,192.0.2.1,2,1,-0.0625,0,0,0,0,0,0.125,0.125,64,Normal")
        result = self.preflight(tasks_from="clock.yml")
        self.assertPlaySucceeded(result)
        self.assertIn("estimated clock error 0.250 seconds", result.stdout)

    def test_validator_clock_rejects_unreliable_tracking_reports(self):
        for correction, dispersion, leap, message in (
            ("0", "0", "Not synchronised", "Chrony is not synchronized"),
            ("nan", "0", "Normal", "invalid Chrony clock uncertainty"),
        ):
            with self.subTest(correction=correction, leap=leap):
                self.write_clock_report(
                    f"C0000201,192.0.2.1,2,1,{correction},0,0,0,0,0,0,{dispersion},64,{leap}"
                )
                self.assertPlayFailed(self.preflight(tasks_from="clock.yml"), message)

    def write_clock_report(self, report):
        self.write_stub(
            "chronyc",
            "import sys\n"
            "assert sys.argv[1:] == ['-n', '-c', 'tracking']\n"
            f"print({report!r})\n",
        )

    def test_dashboard_is_an_opt_in_loopback_service_using_the_verified_node_image(self):
        source = REPO_ROOT / "roles/xian_malachite/templates/docker-compose.yml.j2"
        rendered = self.workdir / "docker-compose.yml"
        for dashboard_options in ({}, {"xian_malachite_dashboard": True}):
            with self.subTest(dashboard_options=dashboard_options):
                result = run_play(
                    self.workdir,
                    variables={**self.variables, **dashboard_options},
                    tasks=[{"ansible.builtin.template": {"src": str(source), "dest": str(rendered)}}],
                )
                self.assertPlaySucceeded(result)
                services = load_yaml(rendered)["services"]
                if not dashboard_options:
                    self.assertEqual(list(services), ["node"])
                    continue

                dashboard = services["dashboard"]
                self.assertEqual(dashboard["image"], services["node"]["image"])
                self.assertEqual(dashboard["network_mode"], "host")
                self.assertEqual(dashboard["entrypoint"], ["xian-dashboard"])
                self.assertEqual(dashboard["command"], [
                    "--rpc-url", "http://127.0.0.1:26657", "--host", "127.0.0.1", "--port", "8080",
                ])
                self.assertNotIn("volumes", dashboard)
                self.assertNotIn("ports", dashboard)
                self.assertTrue(dashboard["read_only"])

    def test_rejects_an_image_from_the_wrong_manifest(self):
        result = self.preflight(xian_malachite_release_manifest_sha256="c" * 64)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("xian_malachite_labels", result.stdout)

    def test_rejects_a_relay_outside_the_private_peer_network(self):
        destination = self.home / "node.json"
        config = json.loads(destination.read_text())
        config["mempool_peers"] = ["198.51.100.1:26658"]
        destination.write_text(json.dumps(config))
        self.assertPlayFailed(self.preflight(), "mempool_peers")
