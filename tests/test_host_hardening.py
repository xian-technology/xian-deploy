import json
from pathlib import Path
import subprocess
import unittest

from ansible_harness import (
    REPO_ROOT,
    PlaybookTestCase,
    load_yaml,
    requires_ansible,
    run_play,
)

ROLE = REPO_ROOT / "roles/host_hardening"
SSHD = Path("/usr/sbin/sshd")


@requires_ansible
@unittest.skipUnless(SSHD.exists(), "sshd is not installed")
class SshHardeningTests(PlaybookTestCase):
    """Run the SSH steps of the role on a copy of /etc/ssh and ask sshd what applies."""

    def setUp(self) -> None:
        super().setUp()
        self.dropins = self.workdir / "sshd_config.d"
        self.dropins.mkdir()
        self.config = self.workdir / "sshd_config"
        self.config.write_text(f"Include {self.dropins}/*.conf\n", encoding="utf-8")
        key = self.workdir / "host_key"
        subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True
        )
        # `sshd -t` needs a host key, and only root can read the ones of the system.
        sshd = self.workdir / "sshd"
        sshd.write_text(f'#!/bin/sh\nexec {SSHD} -h "{key}" "$@"\n', encoding="utf-8")
        sshd.chmod(0o755)

    def harden(self, **settings):
        (block,) = load_yaml(ROLE / "tasks/main.yml")
        steps = [
            {
                name: value
                for name, value in step.items()
                if name not in ("notify", "when")
            }
            for step in block["block"]
            if "manage_ssh" in step["when"]
        ]
        text = json.dumps(steps).replace("/etc/ssh", str(self.workdir))
        text = text.replace(str(SSHD), str(self.workdir / "sshd"))
        text = text.replace('"owner": "root", "group": "root", ', "")
        defaults = load_yaml(ROLE / "defaults/main.yml")
        defaults["xian_host_hardening_ssh_settings"] |= settings
        return run_play(self.workdir, variables=defaults, tasks=json.loads(text))

    def effective(self, name: str) -> str:
        report = subprocess.run(
            [self.workdir / "sshd", "-T", "-f", self.config],
            check=True,
            capture_output=True,
            text=True,
        )
        values = dict(
            line.lower().split(maxsplit=1) for line in report.stdout.splitlines()
        )
        return values[name]

    def test_the_settings_win_over_the_drop_in_of_a_cloud_image(self):
        (self.dropins / "50-cloud-init.conf").write_text("PasswordAuthentication yes\n")
        (self.dropins / "90-xian-hardening.conf").write_text(
            "X11Forwarding yes\nMaxSessions 3\n"
        )
        self.assertPlaySucceeded(self.harden())
        self.assertEqual(self.effective("passwordauthentication"), "no")
        self.assertEqual(self.effective("x11forwarding"), "no")
        self.assertEqual(
            self.effective("maxsessions"), "10", "the older drop-in is gone"
        )

    def test_a_setting_sshd_refuses_never_reaches_its_configuration(self):
        # sshd would not start again after a reboot, and a second run would not notice.
        self.assertPlayFailed(self.harden(MaxAuthTries="three"), "failed to validate")
        self.assertEqual(list(self.dropins.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
