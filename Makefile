ANSIBLE ?= uvx --from ansible-core ansible-playbook
ANSIBLE_INVENTORY_CMD ?= uvx --from ansible-core ansible-inventory
ANSIBLE_LINT ?= uvx --from ansible-lint ansible-lint --profile min

.PHONY: lint test validate
lint:
	$(ANSIBLE_LINT) playbooks roles inventories

test:
	python3 -m unittest discover -s tests

validate:
	$(MAKE) test
	uvx --from ansible-core python tests/check_bds_health.py
	cd tests && uvx --from ansible-core python -m unittest test_node_profile_contract
	cd tests && uvx --from ansible-core python -m unittest test_deploy_configuration test_prepared_genesis test_bds_secret test_upgrade_health_gate test_private_validator_role test_comet_release test_malachite_deploy test_network_snapshot_restore test_push_home test_monitoring_rules test_bootstrap_policy test_snapshot_home_guard
	$(ANSIBLE_INVENTORY_CMD) -i inventories/example/hosts.yml --list >/dev/null
	$(ANSIBLE) --syntax-check playbooks/bootstrap.yml
	$(ANSIBLE) --syntax-check playbooks/push-home.yml
	$(ANSIBLE) --syntax-check playbooks/deploy.yml
	$(ANSIBLE) --syntax-check playbooks/malachite.yml
	$(ANSIBLE) --syntax-check playbooks/health.yml
	$(ANSIBLE) --syntax-check playbooks/status.yml
	$(ANSIBLE) --syntax-check playbooks/restart.yml
	$(ANSIBLE) --syntax-check playbooks/stop.yml
	$(ANSIBLE) --syntax-check playbooks/upgrade.yml
	$(ANSIBLE) --syntax-check playbooks/restore-network-snapshot.yml
	$(ANSIBLE) --syntax-check playbooks/smoke.yml
