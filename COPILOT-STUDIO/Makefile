PYTHON ?= python3

.PHONY: all test validate manifest package package-autotask relay smoke clean

all: validate test

test:
	$(PYTHON) tests/run_tests.py -v

validate:
	$(PYTHON) tools/validate_skills.py

manifest:
	$(PYTHON) tools/build_manifest.py

package:
	$(PYTHON) tools/package_agents.py

# Autotask is the active deliverable. Use this for the tenant pilot.
package-autotask:
	$(PYTHON) tools/package_agents.py kaseya-autotask

# Local relay. Reads AUTOTASK_ZONE/AUTOTASK_TARGET, AUTOTASK_USERNAME,
# AUTOTASK_SECRET, RELAY_API_KEY, RELAY_PORT from the environment.
relay:
	$(PYTHON) tools/autotask_relay_server.py

# initialize + tools/list through the relay. Reads RELAY_URL/RELAY_API_KEY.
smoke:
	$(PYTHON) tools/autotask_smoke.py

clean:
	rm -rf dist
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
