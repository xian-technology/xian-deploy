"""Run repository roles on localhost with Ansible's real templater.

These checks need ansible-core. `make validate` runs them through
`uv run --with ansible-core`; plain `python3 -m unittest` skips them.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

try:
    import ansible  # noqa: F401
except ImportError:  # pragma: no cover - depends on the interpreter
    HAS_ANSIBLE = False
else:
    HAS_ANSIBLE = True

requires_ansible = unittest.skipUnless(HAS_ANSIBLE, "ansible-core is not importable")


def load_yaml(path: Path):
    import yaml  # ansible-core depends on PyYAML

    return yaml.safe_load(path.read_text(encoding="utf-8"))


def run_play(
    workdir: Path,
    *,
    variables: dict,
    tasks: list[dict],
) -> subprocess.CompletedProcess[str]:
    """Run tasks with the supplied native inventory variables on localhost."""

    play = [
        {
            "name": "Exercise deployment roles locally",
            "hosts": "localhost",
            "connection": "local",
            "gather_facts": False,
            "vars": variables,
            "tasks": tasks,
        }
    ]
    playbook = workdir / "play.yml"  # JSON is valid YAML
    playbook.write_text(json.dumps(play, indent=2), encoding="utf-8")
    environment = {
        **os.environ,
        "ANSIBLE_CONFIG": str(REPO_ROOT / "ansible.cfg"),
        "ANSIBLE_ROLES_PATH": str(REPO_ROOT / "roles"),
        "ANSIBLE_LOCALHOST_WARNING": "False",
        "ANSIBLE_INVENTORY_UNPARSED_WARNING": "False",
        "ANSIBLE_NOCOLOR": "1",
    }
    command = [sys.executable, "-m", "ansible.cli.playbook", "-i", "localhost,"]
    return subprocess.run(
        [*command, str(playbook)],
        cwd=REPO_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )


class PlaybookTestCase(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory(prefix="xian-deploy-test-")
        self.addCleanup(directory.cleanup)
        self.workdir = Path(directory.name)

    def assertPlayFailed(self, result, message: str) -> None:  # noqa: N802
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(message, result.stdout)

    def assertPlaySucceeded(self, result) -> None:  # noqa: N802
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
