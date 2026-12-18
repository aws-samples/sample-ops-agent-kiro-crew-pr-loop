.PHONY: test

# Byte-compile every Python module, then run the unit tests for the
# dependency-free proxy modules (validation, router, error_handler).
test:
	python3 -m compileall -q backend && uv run --with pytest python -m pytest -q tests
