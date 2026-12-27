"""Render real user units and exercise their lifecycle guards without a daemon."""

import hashlib
import json
import re
import shutil

from ansible_harness import REPO_ROOT, PlaybookTestCase, load_yaml, requires_ansible, run_play

IMAGE = "registry.invalid/xian@sha256:" + "a" * 64
POSTGRES = "docker.io/library/postgres@sha256:" + "b" * 64
GRAPHQL = "registry.invalid/reader@sha256:" + "c" * 64
ROLE = REPO_ROOT / "roles/xian_malachite"


@requires_ansible
class QuadletTest(PlaybookTestCase):
    def setUp(self):
        super().setUp()
        self.variables = {
            "xian_container_runtime": "podman",
            "xian_malachite_action": "restart",
            "xian_malachite_runtime_dir": str(self.workdir),
            "xian_malachite_image": IMAGE,
            "xian_malachite_home": "/srv/node",
            "xian_malachite_config_sha256": "d" * 64,
            "ansible_facts": {"getent_passwd": {"xian-node": ["x", "1001", "1001", "", "/home/xian-node"]}},
        }

    def test_bootstrap_limits_quadlets_to_supported_systemd_hosts(self):
        tasks = load_yaml(REPO_ROOT / "roles/podman_host/tasks/check.yml")
        controllers = self.workdir / "cgroup.controllers"
        tasks[0]["ansible.builtin.stat"]["path"] = str(controllers)
        facts = {"distribution": "Debian", "distribution_release": "trixie",
                 "architecture": "aarch64", "service_mgr": "systemd"}

        def check(**overrides):
            return run_play(self.workdir, variables={"ansible_facts": {**facts, **overrides}}, tasks=tasks)

        self.assertPlayFailed(check(), "cgroups v2")
        controllers.touch()
        self.assertPlaySucceeded(check())
        self.assertPlaySucceeded(check(distribution="Ubuntu", distribution_release="resolute"))
        self.assertPlayFailed(check(distribution_release="bookworm"), "trixie")
        self.assertPlayFailed(check(service_mgr="openrc"), "systemd")

    def test_require_qualified_images_and_literal_unit_labels_before_host_access(self):
        for options, guard in [
            ({"xian_malachite_image": "node@sha256:" + "1" * 64}, "fully qualified"),
            ({"xian_malachite_profile_python": "/usr/bin/python3.14\nExec=unexpected"}, "xian_malachite_profile_python"),
            ({"xian_malachite_app_sha256": "bad\nExec=unexpected"}, "xian_malachite_app_sha256"),
        ]:
            result = run_play(self.workdir, variables={**self.variables, **options}, tasks=[
                {"ansible.builtin.import_role": {"name": "xian_malachite", "tasks_from": "rootless"}},
            ])
            self.assertPlayFailed(result, guard)

    def render(self, **options):
        # Import the same role defaults and computed arguments as the playbook.
        result = run_play(self.workdir, variables={**self.variables, **options}, tasks=[
            {"ansible.builtin.import_role": {"name": "xian_malachite", "tasks_from": "engine"}, "when": False},
            {"ansible.builtin.template": {
                "src": str(ROLE / "templates/xian.container.j2"),
                "dest": str(self.workdir / "{{ item }}.container"),
            }, "loop": "{{ xian_unit_images.keys() | list }}"},
        ])
        self.assertPlaySucceeded(result)
        return {file.stem: file.read_text() for file in self.workdir.glob("*.container")}

    def test_clock_check_runs_before_each_validator_start(self):
        for runtime, options in [
            ("native", {}),
            ("integrated", {"xian_malachite_profile_python": "/opt/python/bin/python3.14"}),
        ]:
            units = self.render(
                **options,
                xian_malachite_runtime=runtime,
                xian_malachite_validator_address="a" * 40,
                xian_malachite_dashboard=runtime == "integrated",
            )
            service = units["node"].split("[Service]")[1].split("[Install]")[0]
            python = options.get("xian_malachite_profile_python", "/usr/bin/python3.14")
            self.assertIn(f"ExecStartPre=/usr/bin/env PATH=/usr/bin:/bin {python} -I {self.workdir}/check_clock.py",
                          service.splitlines())
            self.assertIn("Restart=always", service.splitlines())
            self.assertIn("RestartSec=5", service.splitlines())
        self.assertNotIn("check_clock.py", units["dashboard"])

    def test_clock_check_skips_non_signing_nodes(self):
        self.assertNotIn("check_clock.py", self.render()["node"])
        self.assertNotIn("check_clock.py", self.render(xian_malachite_validator_address=None)["node"])

    def test_native_maps_the_validator_to_the_node_owner(self):
        units = self.render(xian_malachite_runtime="native")
        self.assertEqual(list(units), ["node"])
        node = units["node"]
        for line in [
            "Image=" + IMAGE, "Pull=never", "UserNS=keep-id:uid=10001,gid=10001",
            "User=10001:10001", "ReadOnly=true", "NoNewPrivileges=true", "DropCapability=all",
            "Volume=/srv/node:/var/lib/xian/malachite:rw,z", "Network=host",
            "WantedBy=default.target", f"ConditionPathExists=!{self.workdir}/stopped",
        ]:
            self.assertIn(line, node.splitlines())

    def test_integrated_sidecars_keep_credentials_and_ports_private(self):
        units = self.render(
            xian_malachite_profile="indexer", xian_malachite_dashboard=True,
            xian_malachite_postgres_image=POSTGRES, xian_malachite_graphql_image=GRAPHQL,
            xian_malachite_canonical_genesis={"stdout": "e" * 64},
        )
        self.assertEqual(set(units), {"node", "dashboard", "postgres", "graphql"})
        # The node stops before its database, but never waits for it: the index follower reconnects. systemd would
        # leave the node down after a slow database start, and end a long crash recovery at the start timeout.
        self.assertIn("After=xian-postgres.service", units["node"])
        self.assertNotIn("Requires=", units["node"])
        self.assertNotIn("Notify=", units["postgres"])
        self.assertIn("PublishPort=127.0.0.1:55432:5432", units["postgres"])
        self.assertIn("Image=" + POSTGRES, units["postgres"])
        self.assertIn("Image=" + GRAPHQL, units["graphql"])
        self.assertIn("POSTGRAPHILE_GENESIS_SHA256=" + "e" * 64, units["graphql"])
        self.assertIn("--host 127.0.0.1 --port 8080", units["dashboard"])
        for secret, consumers in {"admin": {"postgres"}, "bds": {"postgres", "node"},
                                  "reader": {"postgres", "graphql"}}.items():
            self.assertEqual({name for name, unit in units.items()
                              if f"/run/secrets/xian_{secret}:ro,z" in unit}, consumers)

    def test_restart_rejects_rebinding_after_container_removal(self):
        target = {"uid": "1001", "home": "/srv/node", "runtime": "integrated",
                  "profile": "", "services": ["xian-node.service"]}
        record = {"target": target, "images": {"node": IMAGE}}
        (self.workdir / "quadlet.json").write_text(json.dumps(record))
        for change, guard in [
            ({"xian_malachite_home": "/srv/other"}, "saved.target"),
            ({"xian_malachite_image": POSTGRES}, "saved.images"),
        ]:
            result = run_play(self.workdir, variables={**self.variables, **change}, tasks=[
                {"ansible.builtin.import_role": {"name": "xian_malachite", "tasks_from": "installed_target"}},
            ])
            self.assertPlayFailed(result, guard)


# Stands in for runuser, podman and the systemd user manager. A container keeps the unit it was started from.
HOST = '''
import json, os, sys
from pathlib import Path
work = Path(__file__).parent
running = work / "running"
unit = work / "units/xian-node.container"
command = sys.argv[1:]
if command[:2] == ["systemctl", "--user"]:
    action = command[2]
    if action == "restart" or action == "start" and not running.exists():
        running.write_text(unit.read_text())
    if action == "show":
        print(f"SourcePath={unit}", "DropInPaths=", sep="\\n")
elif command[:3] == ["podman", "container", "exists"]:
    sys.exit(0 if running.exists() else 1)
elif command[:3] == ["podman", "container", "inspect"]:
    [image] = [line[6:] for line in running.read_text().splitlines() if line.startswith("Image=")]
    mount = {"Type": "bind", "Source": "/srv/node", "Destination": "/var/lib/xian/malachite", "RW": True}
    print(json.dumps([{"ImageName": image, "Mounts": [mount]}]))
'''


@requires_ansible
class InterruptedQuadletTest(PlaybookTestCase):
    """Stop a run before every step that changes the host, then repeat it as the operator would."""

    def setUp(self):
        super().setUp()
        (self.workdir / "host.py").write_text(HOST)
        self.tasks = self.workdir / "roles/xian_malachite/tasks/quadlet.yml"
        shutil.copytree(ROLE, self.tasks.parents[1])
        # Only root may hand files to root.
        self.source = re.sub(r"\n +(owner|group): root", "", self.tasks.read_text())

    def manage(self, action, *, config="d", image=IMAGE, stop_before=None):
        source = self.source
        if stop_before:
            source, found = re.subn(
                rf"( *)- name: {re.escape(stop_before)}\n",
                r"\1- ansible.builtin.fail: {msg: connection lost}\n\g<0>", source)
            self.assertEqual(found, 1, stop_before)
        self.tasks.write_text(source)
        return run_play(self.workdir, variables={}, tasks=[{"ansible.builtin.import_role": {
            "name": "xian_malachite", "tasks_from": "quadlet"}, "vars": {
            "xian_container_runtime": "podman",
            "xian_malachite_action": action,
            "xian_malachite_runtime_dir": str(self.workdir / "runtime"),
            "xian_malachite_home": "/srv/node",
            "xian_malachite_image": image,
            "xian_malachite_config_sha256": config * 64,
            "xian_node_uid": "1001",
            "xian_quadlet_dir": str(self.workdir / "units"),
            "xian_user_command": ["python3", str(self.workdir / "host.py")],
        }}])

    def assertInstalled(self, config, image):  # noqa: N802
        unit = (self.workdir / "units/xian-node.container").read_text()
        self.assertIn("Image=" + image, unit.splitlines())
        self.assertIn("Label=io.xian.config-sha256=" + config * 64, unit.splitlines())
        self.assertEqual((self.workdir / "running").read_text(), unit)
        record = json.loads((self.workdir / "runtime/quadlet.json").read_text())
        self.assertEqual(record["images"], {"node": image})
        self.assertEqual(record["checksums"], {"node": hashlib.sha256(unit.encode()).hexdigest()})

    def test_a_repeated_run_finishes_what_an_interrupted_one_began(self):
        # The first installation, then changes of an installed node.
        approved = [("d", IMAGE), ("e", POSTGRES)]
        for step in [
            "Generate the systemd user services",
            "Install only the verified digest-pinned Quadlets",
            "Generate the systemd user services",
            "Keep an explicit stop effective across reboots",
            "Apply the operation in the dedicated systemd user manager",
            "Checksum the installed units",
            "Confirm every rootless service is active",
        ]:
            config, image = approved[0]
            with self.subTest(step=step, config=config):
                self.assertPlayFailed(
                    self.manage("deploy", config=config, image=image, stop_before=step), "connection lost")
                self.assertPlaySucceeded(self.manage("deploy", config=config, image=image))
                self.assertInstalled(config, image)
            approved.reverse()

    def test_an_unfinished_change_can_be_taken_back(self):
        self.assertPlaySucceeded(self.manage("deploy"))
        self.assertPlayFailed(
            self.manage("upgrade", config="e", image=POSTGRES, stop_before="Checksum the installed units"),
            "connection lost")
        self.assertPlayFailed(self.manage("status", config="e", image=POSTGRES), "did not finish")
        self.assertPlaySucceeded(self.manage("deploy"))
        self.assertInstalled("d", IMAGE)

    def test_a_repeated_deploy_keeps_the_running_node(self):
        self.assertPlaySucceeded(self.manage("deploy"))
        (self.workdir / "running").write_text("Image=" + IMAGE)
        self.assertPlaySucceeded(self.manage("deploy"))
        self.assertEqual((self.workdir / "running").read_text(), "Image=" + IMAGE)
