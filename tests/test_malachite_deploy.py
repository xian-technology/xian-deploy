"""Verify the native deploy preflight with the actual Ansible evaluator."""

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

from test_release_auth import IMAGE, Ceremony

from ansible_harness import REPO_ROOT, PlaybookTestCase, load_yaml, requires_ansible, run_play


@requires_ansible
class MalachiteDeployTest(PlaybookTestCase):
    def test_default_inventory_uses_native_bindings_without_trust_pins(self):
        result = subprocess.run(
            [sys.executable, "-m", "ansible.cli.inventory", "--list"],
            cwd=REPO_ROOT,
            env={**os.environ, "ANSIBLE_CONFIG": str(REPO_ROOT / "ansible.cfg")},
            capture_output=True,
            text=True,
            check=True,
        )
        inventory = json.loads(result.stdout)
        self.assertEqual(inventory["xian_nodes"]["hosts"], ["validator"])
        host = inventory["_meta"]["hostvars"]["validator"]
        self.assertEqual(host["xian_container_runtime"], "docker")
        self.assertEqual(host["ansible_host"], "validator.example.invalid")
        self.assertEqual(host["xian_malachite_image"], "")
        self.assertEqual(host["xian_malachite_genesis_sha256"], "")

    def test_operator_playbooks_select_native_lifecycle(self):
        for playbook, action in {
            "deploy": "deploy",
            "health": "status",
            "restart": "restart",
            "smoke": "status",
            "status": "status",
            "stop": "stop",
            "upgrade": "upgrade",
        }.items():
            with self.subTest(playbook=playbook):
                imported, = load_yaml(REPO_ROOT / "playbooks" / f"{playbook}.yml")
                self.assertEqual(imported["ansible.builtin.import_playbook"], "malachite.yml")
                self.assertEqual(imported["vars"]["xian_malachite_action"], action)

    def test_only_a_start_waits_for_a_node_that_does_not_answer(self):
        rpc = next(
            task for task in load_yaml(REPO_ROOT / "roles/xian_malachite/tasks/main.yml")
            if task.get("register") == "xian_malachite_status"
        )
        for action, seconds in {"status": 4, "deploy": 90, "upgrade": 90, "restart": 90}.items():
            with self.subTest(action=action):
                variables = {"xian_malachite_action": action, "retries": str(rpc["retries"])}
                expected = f"retries | int * {rpc['delay']} == {seconds}"
                self.assertPlaySucceeded(run_play(self.workdir, variables=variables, tasks=[
                    {"ansible.builtin.assert": {"that": [expected]}},
                ]))

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        args = Ceremony(work.name).arguments()
        cls.approval = dict(zip(args[::2], args[1::2]))
        native = tempfile.TemporaryDirectory()
        cls.addClassCleanup(native.cleanup)
        args = Ceremony(native.name, manifest=json.dumps({
            "runtime": "native", "schema_version": 1, "images": {"validator": "xian-validator"},
            "consensus": {"engine": "malachite"},
        }).encode()).arguments()
        cls.native_approval = dict(zip(args[::2], args[1::2]))

    def setUp(self):
        super().setUp()
        self.home = self.workdir / '$MALACHITE_TEST_HOME:literal,"quoted"'
        application_config = self.home / "app" / "config"
        application_config.mkdir(parents=True)
        genesis = application_config / "genesis.json"
        genesis.write_bytes(b'{"chain_id":"rehearsal"}\n')
        (self.home / "node.json").write_text(json.dumps({
            "genesis_path": "app/config/genesis.json",
            "abci_addr": "/run/xian/malachite.sock",
            "data_dir": "consensus",
            "network_key": "network.key",
            "peer_tls": {"key":"peer-tls.key","peers":[]},
            "rpc_addr": "127.0.0.1:26657",
            "p2p_addr": "/ip4/10.0.0.2/tcp/26656",
            "mempool_addr": "10.0.0.2:26658",
        }))
        self.image = IMAGE
        self.recipe = self.approval["--manifest-sha256"]
        self.binary_dir = self.workdir / "bin"
        self.binary_dir.mkdir()
        self.write_stub(
            "cosign",
            "import sys\n"
            "assert sys.argv[1:] == ['verify', '--certificate-identity', 'release-workflow', "
            f"'--certificate-oidc-issuer', 'test-issuer', {self.image!r}]\n",
        )
        self.write_image_stub({"Labels": {
            "org.xian.consensus.engine": "malachite", "io.xian.release.manifest-sha": self.recipe,
        }})
        self.variables = {
            "xian_malachite_profile_python": sys.executable,
            "xian_malachite_config_sha256": "f" * 64,
            "xian_malachite_action": "deploy",
            "xian_malachite_chain_id": "rehearsal",
            "xian_malachite_peer_id": "peer",
            "xian_malachite_peer_tls_pin": "f" * 64,
            "xian_malachite_release_manifest": str(self.approval["--manifest"]),
            "xian_malachite_release_state": str(self.workdir / "approved.db"),
            "xian_malachite_release_root": str(self.approval["--root"]),
            "xian_malachite_release_root_sha256": self.approval["--root-sha256"],
            "xian_malachite_release_repository": str(self.approval["--repository"]),
            "xian_malachite_release_sequence": 9,
            "xian_malachite_release_expires": int(self.approval["--expires"]),
            "xian_malachite_private_ip": "10.0.0.2",
            "xian_malachite_home": str(self.home),
            "xian_malachite_image": self.image,
            "xian_malachite_genesis_sha256": hashlib.sha256(genesis.read_bytes()).hexdigest(),
            "xian_malachite_release_manifest_sha256": self.recipe,
            "xian_malachite_signer_identity": "release-workflow",
            "xian_malachite_signer_issuer": "test-issuer",
        }

    def write_image_stub(self, image_config, image_os="linux"):
        self.write_stub(
            "docker",
            "import csv, json, sys\n"
            "args = sys.argv[1:]\n"
            f"if args == ['pull', {self.image!r}]:\n"
            "    print('pulled')\n"
            f"elif args == ['image', 'inspect', {self.image!r}]:\n"
            f"    print({json.dumps([{'Config': image_config, 'Os': image_os}])!r})\n"
            "elif args[:4] == ['run', '--rm', '--network', 'none']:\n"
            "    assert args[-3:] == ['--config', '/var/lib/xian/malachite/node.json', 'check-config']\n"
            "    mount, = csv.reader([args[args.index('--mount') + 1]])\n"
            f"    assert mount == ['type=bind', {'source=' + str(self.home)!r}, "
            "'target=/var/lib/xian/malachite', 'readonly']\n"
            f"    config = json.load(open({str(self.home / 'node.json')!r}))\n"
            "    address = 'validator' if config.get('validator_key') else None\n"
            "    print(json.dumps({'chain_id': 'rehearsal', 'peer_id': 'peer', 'peer_tls_pin': 'f'*64, 'validator_address': address}))\n"
            "elif args == ['compose', '--file', 'docker-compose.yml', 'ps', '--all', '--quiet', 'node']:\n"
            "    print('node-cid')\n"
            "elif args == ['inspect', 'node-cid']:\n"
            "    print(json.dumps([{'Config': {'Image': 'old-image'}, 'Mounts': [{"
            "'Type': 'bind', 'Source': '/different/home', 'Destination': '/var/lib/xian/malachite', 'RW': True}]}]))\n"
            "elif args == ['compose', '--file', 'docker-compose.yml', 'stop']:\n"
            "    print('stopped without removing the container')\n"
            "else:\n"
            "    raise SystemExit(2)\n",
        )

    def write_stub(self, name, source):
        executable = self.binary_dir / name
        executable.write_text(f"#!{sys.executable}\n{source}")
        executable.chmod(0o700)

    def preflight(self, *, tasks_from="verify_release.yml", **overrides):
        overrides.setdefault("xian_malachite_config_sha256", hashlib.sha256((self.home / "node.json").read_bytes()).hexdigest())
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
                "MALACHITE_TEST_HOME": "other",
            },
            check=False,
            capture_output=True,
            text=True,
        )

    def native_preflight(self, *, runtime="native", image_os="linux", config=None, **overrides):
        manifest = self.native_approval
        self.variables.update(
            xian_malachite_runtime="native",
            xian_malachite_profile="archive",
            xian_malachite_release_manifest=str(manifest["--manifest"]),
            xian_malachite_release_root=str(manifest["--root"]),
            xian_malachite_release_root_sha256=manifest["--root-sha256"],
            xian_malachite_release_repository=str(manifest["--repository"]),
            xian_malachite_release_expires=int(manifest["--expires"]),
            xian_malachite_release_manifest_sha256=manifest["--manifest-sha256"],
        )
        self.write_image_stub({
            "Entrypoint": ["/usr/local/bin/xian-validator"], "User": "10001:10001",
            "Labels": {
                "org.xian.consensus.engine": "malachite",
                "io.xian.release.manifest-sha": manifest["--manifest-sha256"],
                "io.xian.runtime": runtime,
            },
            **(config or {}),
        }, image_os)
        return self.preflight(**overrides)

    def prepare_native(self):
        node = self.home / "node.json"
        config = json.loads(node.read_text())
        config.update(genesis_path="genesis.json", metrics_addr="10.0.0.2:26660",
                      abci_addr="/var/lib/xian/malachite/app/replay.sock")
        node.write_text(json.dumps(config))
        shutil.copyfile(self.home / "app/config/genesis.json", self.home / "genesis.json")
        (self.home / "app/replay-seed").write_text(self.variables["xian_malachite_genesis_sha256"])
        data = self.home / "app/xian/lmdb/data.mdb"
        data.parent.mkdir(parents=True)
        data.write_bytes(b"fixture")

    def test_native_signed_preflight_before_and_after_initialization(self):
        self.prepare_native()
        self.assertPlaySucceeded(self.native_preflight())
        shutil.rmtree(self.home / "app")
        self.assertPlayFailed(self.native_preflight(), "Read the prepared node")
        result = self.native_preflight(xian_malachite_action="verify")
        self.assertPlaySucceeded(result)
        self.assertNotIn("skipping: [localhost]", result.stdout.split("Fetch the signed")[1].split("TASK")[0])
        self.assertFalse((self.home / "app").exists())

    def test_native_rejects_runtime_or_image_mismatch(self):
        self.prepare_native()
        self.assertPlayFailed(self.native_preflight(runtime="integrated"), "io.xian.runtime")
        for key, value in (("Entrypoint", ["run-node"]), ("Cmd", ["init"]), ("User", "root")):
            with self.subTest(field=key):
                self.assertPlayFailed(self.native_preflight(config={key: value}), key)
        self.assertPlayFailed(self.native_preflight(image_os="other"), "Os")

    def test_native_refuses_integrated_sidecars_and_layout(self):
        self.assertPlayFailed(self.native_preflight(), "Read the prepared node")
        self.prepare_native()
        self.assertPlayFailed(self.native_preflight(xian_malachite_dashboard=True), "dashboard")
        self.assertPlayFailed(self.native_preflight(xian_malachite_profile="indexer"), "indexer")

    def test_cannot_upgrade_a_home_to_a_different_runtime(self):
        self.assertPlayFailed(
            self.installed_target(action="upgrade", xian_malachite_runtime="native"), "io.xian.runtime"
        )

        self.assertPlayFailed(
            self.installed_target(action="upgrade", runtime_label="native"), "io.xian.runtime"
        )
        self.assertPlaySucceeded(
            self.installed_target(runtime_label="native", xian_malachite_runtime="native")
        )

    def test_unknown_engine_never_falls_back_to_docker(self):
        self.assertPlayFailed(self.preflight(xian_container_runtime="auto"), "xian_container_runtime")

    def test_podman_refuses_unsafe_unit_paths_before_accessing_the_host(self):
        # Use the role default. The local uv interpreter can live under a hidden directory.
        del self.variables["xian_malachite_profile_python"]
        self.assertPlayFailed(self.preflight(xian_container_runtime="podman"), "xian_malachite_home")

    def test_docker_refuses_a_quadlet_installation(self):
        runtime = self.workdir / "runtime"
        runtime.mkdir()
        (runtime / "quadlet.json").write_text("{}")
        self.assertPlayFailed(self.preflight(
            tasks_from="main.yml", xian_malachite_action="stop", xian_malachite_runtime_dir=str(runtime),
        ), "different container runtime")

    def test_accepts_signed_release_bound_to_prepared_replica(self):
        self.assertPlaySucceeded(self.preflight())

    def test_local_validator_journal_must_survive_container_replacement(self):
        destination = self.home / "node.json"
        config = json.loads(destination.read_text())
        config["validator_key"] = "validator.key"
        for path in ("/tmp/journal.redb", "../journal.redb"):
            with self.subTest(path=path):
                config["signing_state"] = path
                destination.write_text(json.dumps(config))
                self.assertPlayFailed(
                    self.preflight(xian_malachite_validator_address="validator"),
                    "signing_state",
                )

    def test_deploy_or_upgrade_refuses_to_replace_the_installed_prepared_home(self):
        runtime = self.workdir / "runtime"
        runtime.mkdir()
        compose = runtime / "docker-compose.yml"
        compose.write_text("installed runtime\n")
        for action in ("deploy", "upgrade"):
            with self.subTest(action=action):
                result = self.preflight(
                    tasks_from="main.yml",
                    xian_malachite_action=action,
                    xian_malachite_runtime_dir=str(runtime),
                )
                self.assertPlayFailed(result, "xian_malachite_home_mounts")
                self.assertEqual(compose.read_text(), "installed runtime\n")

    def test_stop_preserves_the_installed_container_for_a_checked_restart(self):
        runtime = self.workdir / "runtime"
        runtime.mkdir()
        result = self.preflight(
            tasks_from="main.yml", xian_malachite_action="stop",
            xian_malachite_runtime_dir=str(runtime),
        )
        self.assertPlaySucceeded(result)

    def test_rejects_a_mismatched_prepared_genesis(self):
        self.assertPlayFailed(
            self.preflight(xian_malachite_genesis_sha256="d" * 64),
            "xian_malachite_home_metadata.genesis_sha256",
        )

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

    def test_payment_verification_defaults_to_parallel_and_can_run_serially(self):
        source = REPO_ROOT / "roles/xian_malachite/templates/docker-compose.yml.j2"
        rendered = self.workdir / "docker-compose.yml"
        for options, processes in (({}, "2"), ({"xian_malachite_parallel_verification": False}, "1")):
            with self.subTest(options=options):
                result = run_play(
                    self.workdir,
                    variables={**self.variables, **options},
                    tasks=[{"ansible.builtin.template": {"src": str(source), "dest": str(rendered)}}],
                )
                self.assertPlaySucceeded(result)
                node = load_yaml(rendered)["services"]["node"]
                self.assertEqual(node["environment"]["XIAN_MATRICT_VERIFY_PROCESSES"], processes)

    def test_a_newly_approved_configuration_changes_the_node_service(self):
        # Compose only replaces a container when its service definition changes.
        source = REPO_ROOT / "roles/xian_malachite/templates/docker-compose.yml.j2"
        rendered = self.workdir / "docker-compose.yml"
        nodes = []
        for options in (
            {},
            {"xian_malachite_config_sha256": "c" * 64},
            {"xian_malachite_app_sha256": "d" * 64},
        ):
            self.assertPlaySucceeded(run_play(
                self.workdir,
                variables={**self.variables, **options},
                tasks=[{"ansible.builtin.template": {"src": str(source), "dest": str(rendered)}}],
            ))
            nodes.append(load_yaml(rendered)["services"]["node"])
        self.assertNotEqual(nodes[0], nodes[1])
        self.assertNotEqual(nodes[0], nodes[2])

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
                self.assertTrue(all(service["restart"] == "unless-stopped" for service in services.values()))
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

    def test_compose_preserves_dollars_in_the_verified_home_path(self):
        docker = shutil.which("docker")
        if not docker or subprocess.run([docker, "compose", "version"], capture_output=True).returncode:
            self.skipTest("Docker Compose is required to resolve the rendered project")
        source = REPO_ROOT / "roles/xian_malachite/templates/docker-compose.yml.j2"
        rendered = self.workdir / "docker-compose.yml"
        home = self.workdir / "$MALACHITE_TEST_HOME"
        self.assertPlaySucceeded(run_play(
            self.workdir,
            variables={**self.variables, "xian_malachite_home": str(home)},
            tasks=[{"ansible.builtin.template": {"src": str(source), "dest": str(rendered)}}],
        ))
        result = subprocess.run(
            [docker, "compose", "-f", str(rendered), "config", "--format", "json"],
            env={**os.environ, "MALACHITE_TEST_HOME": "other"},
            capture_output=True,
            text=True,
            check=True,
        )
        configured = json.loads(result.stdout)["services"]["node"]["volumes"][0]["source"]
        # Compose versions that emit reusable configuration escape literal dollars again.
        self.assertEqual(configured.replace("$$", "$"), str(home))

    def installed_target(self, *, action="restart", image=None, destination="/var/lib/xian/malachite",
                         writable=True, overlay=False, profile=None, images=None, database_image=None,
                         runtime_label=None, **options):
        runtime = self.workdir / "runtime"
        runtime.mkdir(exist_ok=True)
        installed = [{
            "Config": {"Image": image or self.image},
            "Mounts": [{
                "Type": "bind", "Source": str(self.home), "Destination": destination, "RW": writable,
            }],
        }]
        if profile:
            installed[0]["Config"]["Labels"] = {"io.xian.profile": profile}
        if runtime_label:
            installed[0]["Config"].setdefault("Labels", {})["io.xian.runtime"] = runtime_label
        if overlay:
            installed[0]["Mounts"].append({
                "Type": "bind", "Source": str(self.workdir / "other-config"),
                "Destination": "/var/lib/xian/malachite/app/config", "RW": True,
            })
        self.write_stub(
            "docker",
            "import sys\n"
            "args = sys.argv[1:]\n"
            "compose = ['compose', '--file', 'docker-compose.yml']\n"
            "if args == compose + ['config', '--images']:\n"
            f"    print({chr(10).join(images or [self.image])!r})\n"
            "elif args == compose + ['ps', '--all', '--quiet', 'postgres']:\n"
            "    print('postgres-cid')\n"
            "elif args == ['inspect', 'postgres-cid']:\n"
            f"    print({json.dumps([{'Config': {'Image': database_image or options.get('xian_malachite_postgres_image')}}])!r})\n"
            "elif args == compose + ['ps', '--all', '--quiet', 'node']:\n"
            "    print('node-cid')\n"
            "elif args == ['inspect', 'node-cid']:\n"
            f"    print({json.dumps(installed)!r})\n"
            "else:\n"
            "    raise SystemExit(2)\n",
        )
        return self.preflight(
            tasks_from="installed_target.yml", xian_malachite_action=action, **options,
            xian_malachite_runtime_dir=str(runtime),
        )

    def test_restart_requires_home_bound_writable_to_runtime_destination(self):
        self.assertPlaySucceeded(self.installed_target())
        for overrides in ({"destination": "/unused"}, {"writable": False}):
            with self.subTest(overrides=overrides):
                self.assertPlayFailed(self.installed_target(**overrides), "xian_malachite_home_mounts")
        self.assertPlayFailed(self.installed_target(overlay=True), "xian_malachite_runtime_mounts")

    def test_only_upgrade_can_replace_the_installed_image(self):
        self.assertPlaySucceeded(self.installed_target(action="upgrade", image="previous-image"))
        self.assertPlayFailed(self.installed_target(image="previous-image"), "Config.Image")

    def test_rejects_an_image_from_the_wrong_manifest(self):
        docker = self.binary_dir / "docker"
        docker.write_text(docker.read_text().replace(self.recipe, "c" * 64))
        self.assertPlayFailed(self.preflight(), "xian_malachite_labels")

    def test_rejects_untrusted_manifest_bytes(self):
        result = self.preflight(xian_malachite_release_manifest_sha256="c" * 64)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("manifest digest", result.stdout)

    def test_requires_offline_approval_before_any_container_action(self):
        self.binary_dir.joinpath("docker").unlink()
        result = self.preflight(xian_malachite_release_repository=str(self.home))
        self.assertPlayFailed(result, "timestamp.json")
        self.assertNotIn("Fetch the signed", result.stdout)

    def test_requires_inventory_peer_and_config_pins(self):
        self.assertPlayFailed(self.preflight(xian_malachite_peer_tls_pin="e" * 64), "peer_tls_pin")
        self.assertPlayFailed(self.preflight(xian_malachite_config_sha256="e" * 64), "config_sha256")

    def test_rejects_a_relay_outside_the_private_peer_network(self):
        destination = self.home / "node.json"
        config = json.loads(destination.read_text())
        config["mempool_peers"] = ["198.51.100.1:26658"]
        destination.write_text(json.dumps(config))
        self.assertPlayFailed(self.preflight(), "mempool_peers")

    def profile(self, name, **config):
        node = self.home / "node.json"
        prepared = json.loads(node.read_text())
        for key in ("validator_key", "remote_signer", "retention"):
            prepared.pop(key, None)
        prepared.update(metrics_addr="10.0.0.2:26660", **config)
        node.write_text(json.dumps(prepared))
        app = self.home / "app/config/xian.toml"
        settings = 'metrics_enabled=true\nmetrics_host="10.0.0.2"\n'
        options = {"xian_malachite_profile": name}
        if name == "indexer":
            options["xian_malachite_postgres_image"] = "postgres:18.7@sha256:" + "3" * 64
            settings += (
                'bds_enabled=true\n[bds]\nport=55432\n'
                'password_file="/run/secrets/xian_bds"\nrpc_url="http://127.0.0.1:26657"\n'
            )
        app.write_text(settings)
        options["xian_malachite_app_sha256"] = hashlib.sha256(app.read_bytes()).hexdigest()
        return options

    def test_profile_rejects_mismatched_signing_and_retention(self):
        for profile, config in [
            ("rpc", {"validator_key": "validator.key"}),
            ("indexer", {"remote_signer": {"socket": "signer.sock"}}),
            ("archive", {"retention": {"profile": "replica", "keep_blocks": 100, "archive_confirmed": True}}),
            ("validator", {}),
        ]:
            with self.subTest(profile=profile):
                options = self.profile(profile, **config)
                if config.get("validator_key"):
                    options["xian_malachite_validator_address"] = "validator"
                self.assertPlayFailed(self.preflight(**options), "profile")

    def test_profile_indexer_checks_app_pin_and_sidecar_images(self):
        options = self.profile("indexer")
        self.assertPlaySucceeded(self.preflight(**options))
        self.assertPlayFailed(self.preflight(**options, xian_malachite_graphql_image="latest"), "graphql_image")
        (self.home / "app/config/xian.toml").write_text("bds_enabled=false")
        self.assertPlayFailed(self.preflight(**options), "profile")

    def test_profile_rejects_database_secrets_on_validator(self):
        options = self.profile("validator", validator_key="validator.key")
        options["xian_malachite_validator_address"] = "validator"
        self.assertPlaySucceeded(self.preflight(**options))
        self.assertPlayFailed(self.preflight(**options, xian_malachite_postgres_image=self.image), "profile")

    def test_profile_indexer_compose_isolates_credentials_and_listeners(self):
        opts = self.profile("indexer")
        source = REPO_ROOT / "roles/xian_malachite/templates/docker-compose.yml.j2"
        rendered = self.workdir / "docker-compose.yml"
        for graphql in (False, True):
            if graphql:
                opts["xian_malachite_canonical_genesis"] = {"stdout": "a" * 64}
                opts["xian_malachite_graphql_image"] = "graphql@sha256:" + "4" * 64
            self.assertPlaySucceeded(run_play(
                self.workdir, variables={**self.variables, **opts},
                tasks=[{"ansible.builtin.template": {"src": str(source), "dest": str(rendered)}}],
            ))
            services = load_yaml(rendered)["services"]
            self.assertEqual(services["node"]["secrets"], ["xian_bds"])
            db = services["postgres"]
            self.assertEqual(db["ports"], ["127.0.0.1:55432:5432"])
            self.assertEqual(db["image"], opts["xian_malachite_postgres_image"])
            if not graphql:
                self.assertNotIn("graphql", services)
                continue
            proxy = services["graphql"]
            self.assertEqual(proxy["secrets"], ["xian_reader"])
            self.assertEqual(proxy["environment"]["POSTGRAPHILE_HOST"], "127.0.0.1")
            self.assertEqual(proxy["environment"]["POSTGRAPHILE_REQUIRE_READY"], "1")
            self.assertEqual(proxy["environment"]["POSTGRAPHILE_GENESIS_SHA256"], "a" * 64)

    def test_profile_restart_checks_sidecars_and_rejects_profile_switch(self):
        opts = self.profile("indexer")
        images = [opts["xian_malachite_postgres_image"], self.image]
        self.assertPlaySucceeded(self.installed_target(profile="indexer", images=images, **opts))
        self.assertPlayFailed(self.installed_target(profile="indexer", images=images,
                                                    database_image="old", **opts), "sidecar")
        self.assertPlayFailed(self.installed_target(profile="indexer", images=images[:1], **opts),
                              "installed Compose")
        self.assertPlayFailed(self.installed_target(action="upgrade", profile="indexer",
                                                    xian_malachite_profile="validator"), "io.xian.profile")

    def test_an_archive_requires_a_real_first_block(self):
        tasks = load_yaml(REPO_ROOT / "roles/xian_malachite/tasks/health_profile.yml")
        task = next(item for item in tasks if item.get("when") == "xian_malachite_profile == 'archive'")
        [condition] = task["ansible.builtin.assert"]["that"]
        checks = []
        for value, accepted in [("1", True), (1, True), (2, False), (True, False), (1.9, False), ("1e0", False)]:
            sync = {"earliest_block_height": value}
            checks.append({
                "vars": {"xian_malachite_status": {"json": {"result": {"sync_info": sync}}}},
                "ansible.builtin.assert": {"that": [condition if accepted else f"not ({condition})"]},
            })
        self.assertPlaySucceeded(run_play(self.workdir, tasks=checks, variables={}))

    def test_profile_health_checks_status_before_advancing_an_upgrade(self):
        task = next(
            item for item in load_yaml(REPO_ROOT / "roles/xian_malachite/tasks/main.yml")
            if item.get("register") == "xian_malachite_status"
        )
        identity = {"network": "test", "id": "peer", "version": "xian-malachite/1"}
        checks = []
        for height, syncing, error, accepted in [
            ("8", False, False, True),
            (9, False, False, True),
            (True, False, False, False),
            ("8.5", False, False, False),
            ("8", None, False, False),
            ("8", "false", False, False),
            ("8", True, False, False),
            ("8", False, True, False),
        ]:
            sync = {"latest_block_height": height, "catching_up": syncing}
            reply = {"result": {"node_info": identity, "sync_info": sync}}
            if error:
                reply["error"] = {"code": -1}
            condition = task["until"] if accepted else "not (" + task["until"] + ")"
            checks.append({
                "vars": {"xian_malachite_status": {"status": 200, "json": reply}},
                "ansible.builtin.assert": {"that": [condition]},
            })
        self.assertPlaySucceeded(run_play(
            self.workdir, tasks=checks,
            variables={"xian_malachite_chain_id": "test", "xian_malachite_peer_id": "peer"},
        ))

    def test_profile_health_conditions_reject_rpc_error_and_index_lag(self):
        tasks = REPO_ROOT / "roles/xian_malachite/tasks"
        guards = []
        status = {"json": {"result": {"sync_info": {"latest_block_height": "8"}}}}
        for name in ("main.yml", "health_profile.yml"):
            for task in load_yaml(tasks / name):
                key = task.get("register")
                if key == "xian_malachite_ready":
                    guards.append(("not (" + task["until"] + ")", {
                        key: {"status": 200, "json": {"error": {"code": -1}}}
                    }))
                    for height in ("7", "8", 9, 8.5, "8e1"):
                        condition = task["until"] if height in ("8", 9) else "not (" + task["until"] + ")"
                        guards.append((condition, {
                            key: {"status": 200, "json": {"result": {"height": height}}}
                        }))
                elif key == "xian_malachite_index":
                    healthy = dict(
                        db_status="ok", worker_running=True, index_ready=True, alerts=[],
                        indexed={"indexed_height": 8}, current_block_height=8,
                        index_height_delta=0, height_lag=0,
                    )
                    for code, error, changes in [
                        (0, False, {}),
                        (False, False, {}),
                        (0, True, {}),
                        (0, False, {"index_height_delta": -1}),
                        (0, False, {"index_height_delta": 3}),
                        (0, False, {"alerts": [{"level": "error", "code": "indexing_failed"}]}),
                        (0, False, {"indexed": {"indexed_height": 7}}),
                        (0, False, {"indexed": {"indexed_height": 7}, "current_block_height": 7}),
                        (0, False, {"index_height_delta": False}),
                        (0, False, {"height_lag": 1}),
                        (0, False, {"height_lag": False}),
                    ]:
                        value = base64.b64encode(json.dumps(healthy | changes).encode()).decode()
                        reply = {"result": {"response": {"code": code, "value": value}}}
                        if error:
                            reply["error"] = {"code": -1}
                        expected = type(code) is int and not error and not changes
                        condition = task["until"] if expected else "not (" + task["until"] + ")"
                        guards.append((condition, {
                            **task["vars"], key: {"status": 200, "json": reply}
                        }))
        self.assertEqual(len(guards), 17)
        self.assertPlaySucceeded(run_play(self.workdir, variables={"xian_malachite_status": status}, tasks=[
            {"vars": values, "ansible.builtin.assert": {"that": [expression]}}
            for expression, values in guards
        ]))

    def test_profile_indexer_redeploy_refuses_replacing_a_lost_secret_bundle(self):
        runtime = self.workdir / "runtime"
        runtime.mkdir()
        opts = self.profile("indexer")
        self.write_stub("docker", f"import sys\nassert sys.argv[1:] == ['pull', {opts['xian_malachite_postgres_image']!r}]\n")
        deploy = dict(tasks_from="indexer.yml", xian_malachite_runtime_dir=str(runtime), **opts)
        self.assertPlaySucceeded(self.preflight(**deploy))
        self.assertTrue((runtime / "init-indexer.sql").is_file())
        credentials = runtime / "credentials"
        self.assertTrue((credentials / "xian_bds").is_file())
        credentials.rename(runtime / "original")
        self.assertPlayFailed(self.preflight(
            **deploy, xian_malachite_installed_compose={"stat": {"exists": True}}
        ), "credentials")
        self.assertFalse(credentials.exists())

    def test_profile_graphql_uses_approved_application_for_canonical_digest(self):
        opts = self.profile("indexer")
        opts["xian_malachite_graphql_image"] = "proxy@sha256:" + "5" * 64
        docker = self.binary_dir / "docker"
        marker = self.workdir / "checked"
        source = docker.read_text().replace(
            "elif args[:4] == ['run', '--rm', '--network', 'none']:",
            "elif args[:4] == ['run', '--rm', '--network', 'none'] and 'python' in args:\n"
            f"    assert args[-3] == {self.image!r}\n"
            "    assert args[-2] == '-c' and 'genesis_sha256(loads_wire_json' in args[-1]\n"
            "    assert 'target=/genesis.json,readonly' in args[args.index('--mount') + 1]\n"
            f"    open({str(marker)!r},'w').close()\n"
            "    print('c'*64)\n"
            "elif args[:4] == ['run', '--rm', '--network', 'none']:"
        )
        docker.write_text(source)
        self.assertPlaySucceeded(self.preflight(**opts))
        self.assertTrue(marker.exists())
