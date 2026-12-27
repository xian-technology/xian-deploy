"""Render real user units and exercise their lifecycle guards without a daemon."""

import json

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
        self.assertIn("Requires=xian-postgres.service", units["node"])
        self.assertIn("Notify=healthy", units["postgres"])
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
