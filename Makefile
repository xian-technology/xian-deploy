export UV_PYTHON := 3.14

ANSIBLE ?= uvx --from ansible-core ansible-playbook
ANSIBLE_INVENTORY_CMD ?= uvx --from ansible-core ansible-inventory
ANSIBLE_LINT ?= uvx --from ansible-lint ansible-lint --profile min

.PHONY: lint test validate
lint:
	$(ANSIBLE_LINT) playbooks roles inventories

test:
	uv run --no-project --with ansible-core --with-requirements requirements-tuf.txt python -m unittest discover -s tests

validate: test
	$(ANSIBLE_INVENTORY_CMD) --list >/dev/null
	$(ANSIBLE) --syntax-check playbooks/*.yml
