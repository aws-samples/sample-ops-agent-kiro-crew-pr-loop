"""Put the proxy Lambda package on sys.path so tests import its modules directly."""
import os
import sys

PROXY_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "backend", "rest-api", "proxy")
)
if PROXY_DIR not in sys.path:
    sys.path.insert(0, PROXY_DIR)
