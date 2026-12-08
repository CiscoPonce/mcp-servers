PYTHON ?= python3

.PHONY: all test validate manifest package clean

all: validate test

test:
	$(PYTHON) tests/run_tests.py -v

validate:
	$(PYTHON) tools/validate_skills.py

manifest:
	$(PYTHON) tools/build_manifest.py

package:
	$(PYTHON) tools/package_agents.py

clean:
	rm -rf dist
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
