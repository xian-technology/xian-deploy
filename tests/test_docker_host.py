import base64
import hashlib
import json
import os
import re
import unittest
from unittest import mock

from ansible_harness import (
    REPO_ROOT,
    PlaybookTestCase,
    load_yaml,
    requires_ansible,
    run_play,
)

ROLE = REPO_ROOT / "roles/docker_host"
# Published at https://docs.docker.com/engine/install/debian/
DOCKER_FINGERPRINT = "9DC858229FC7DD38854AE2D88D81803C0EBFCD88"


def public_key_fingerprints(armored: str) -> list[str]:
    """Return the version 4 fingerprint of every primary key (RFC 4880, 12.2)."""
    body = armored.split("\n\n", 1)[1].split("\n=", 1)[0]
    data = base64.b64decode(body)
    fingerprints = []
    while data:
        tag = data[0]
        if tag & 0x40:
            raise ValueError("unexpected packet format")
        length_size = 1 << (tag & 3)
        end = 1 + length_size + int.from_bytes(data[1 : 1 + length_size])
        packet = data[1 + length_size : end]
        if (tag >> 2) & 0xF == 6:
            digest = hashlib.sha1(b"\x99" + len(packet).to_bytes(2) + packet)
            fingerprints.append(digest.hexdigest().upper())
        data = data[end:]
    return fingerprints


class DockerKeyTests(unittest.TestCase):
    def test_the_shipped_key_is_only_the_published_docker_key(self):
        key = (ROLE / "files/docker.asc").read_text(encoding="ascii")
        self.assertEqual(public_key_fingerprints(key), [DOCKER_FINGERPRINT])


@requires_ansible
class DockerHostTests(PlaybookTestCase):
    def run_tasks(self, tasks, *, system="Debian", suite="trixie", machine="x86_64"):
        facts = {
            "distribution": system,
            "distribution_release": suite,
            "architecture": machine,
            "cacheable": True,
        }
        return run_play(
            self.workdir,
            variables=load_yaml(ROLE / "vars/main.yml"),
            tasks=[{"ansible.builtin.set_fact": facts}, *tasks],
        )

    def run_checks(self, *, installed=(), **host):
        """Run the checks against a fake package database and /etc/apt."""
        (self.workdir / "apt/sources.list.d").mkdir(parents=True, exist_ok=True)
        query = self.workdir / "bin/dpkg-query"
        query.parent.mkdir(exist_ok=True)
        lines = "".join(f"echo '{line}'\n" for line in installed)
        query.write_text(f"#!/bin/sh\n{lines}exit 1\n", encoding="utf-8")
        query.chmod(0o755)
        text = json.dumps(load_yaml(ROLE / "tasks/check.yml"))
        tasks = json.loads(text.replace("/etc/apt", str(self.workdir / "apt")))
        path = f"{query.parent}{os.pathsep}{os.environ['PATH']}"
        with mock.patch.dict(os.environ, {"PATH": path}):
            return self.run_tasks(tasks, **host)

    def test_supported_hosts_pass(self):
        for system, suite, machine in (
            ("Ubuntu", "noble", "x86_64"),
            ("Debian", "trixie", "aarch64"),
        ):
            with self.subTest(system=system):
                result = self.run_checks(system=system, suite=suite, machine=machine)
                self.assertPlaySucceeded(result)

    def test_other_hosts_are_refused(self):
        for system, suite, machine in (
            ("Fedora", "", "x86_64"),
            ("Ubuntu", "trixie", "x86_64"),
            ("Debian", "sid", "x86_64"),
            ("Debian", "trixie", "riscv64"),
        ):
            with self.subTest(system=system, suite=suite, machine=machine):
                result = self.run_checks(system=system, suite=suite, machine=machine)
                self.assertPlayFailed(result, "Docker can be installed on Ubuntu")
                self.assertIn(
                    f"This host runs {system} {suite} on {machine}.", result.stdout
                )

    def test_installed_distribution_packages_stop_the_run(self):
        result = self.run_checks(installed=["installed docker.io", "installed runc"])
        self.assertPlayFailed(result, "sudo apt-get remove docker.io runc")

    def test_removed_packages_with_leftover_configuration_pass(self):
        self.assertPlaySucceeded(self.run_checks(installed=["config-files docker.io"]))

    def test_another_docker_source_stops_the_run(self):
        self.assertPlaySucceeded(self.run_checks())
        source = self.workdir / "apt/sources.list.d/docker.list"
        source.write_text(
            "deb https://download.docker.com/linux/debian trixie stable\n"
        )
        self.assertPlayFailed(self.run_checks(), str(source))
        source.write_text(
            "# deb https://download.docker.com/linux/debian trixie stable\n"
        )
        self.assertPlaySucceeded(self.run_checks())

    def test_the_own_docker_source_passes(self):
        self.assertPlaySucceeded(self.run_checks())
        source = self.workdir / "apt/sources.list.d/docker.sources"
        source.write_text("URIs: https://download.docker.com/linux/debian\n")
        self.assertPlaySucceeded(self.run_checks())

    def test_source_matches_the_host(self):
        for system, suite, machine, architecture in (
            ("Ubuntu", "noble", "x86_64", "amd64"),
            ("Debian", "trixie", "aarch64", "arm64"),
        ):
            with self.subTest(system=system):
                target = self.workdir / "docker.sources"
                template = {
                    "src": str(ROLE / "templates/docker.sources.j2"),
                    "dest": str(target),
                }
                result = self.run_tasks(
                    [{"ansible.builtin.template": template}],
                    system=system,
                    suite=suite,
                    machine=machine,
                )
                self.assertPlaySucceeded(result)
                fields = dict(
                    re.findall(r"^([\w-]+): (.*)$", target.read_text(), re.MULTILINE)
                )
                self.assertEqual(
                    fields,
                    {
                        "Types": "deb",
                        "URIs": f"https://download.docker.com/linux/{system.lower()}",
                        "Suites": suite,
                        "Components": "stable",
                        "Architectures": architecture,
                        "Signed-By": "/etc/apt/keyrings/docker.asc",
                    },
                )


if __name__ == "__main__":
    unittest.main()
