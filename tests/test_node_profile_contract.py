"""Use the shared profile fixtures at the Ansible profile-loading boundary."""

import json
from copy import deepcopy

from ansible_harness import REPO_ROOT, PlaybookTestCase, requires_ansible, run_play

FIXTURE = REPO_ROOT.parent / "xian-meta/tests/fixtures/node_profile_v1.json"


@requires_ansible
class NodeProfileContractTest(PlaybookTestCase):
    def test_node_profile_contract(self):
        contract = json.loads(FIXTURE.read_text(encoding="utf-8"))
        for case in contract["cases"]:
            with self.subTest(case=case["name"]):
                profile = deepcopy(contract["profile"])
                if "path" in case:
                    *sections, field = case["path"].split(".")
                    target = profile
                    for section in sections:
                        target = target[section]
                    target[field] = case["value"]
                result = run_play(
                    self.workdir,
                    profile=profile,
                    variables={},
                    tasks=[{"ansible.builtin.assert": {"that": ["xian_monitoring_enabled is false"]}}],
                )
                if "deploy_error" in case:
                    self.assertPlayFailed(result, case["deploy_error"])
                elif case["valid"]:
                    self.assertPlaySucceeded(result)
                else:
                    self.assertPlayFailed(result, case["error"])
