"""The release build's version choice."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "packaging"))
from next_version import next_version  # noqa: E402

assert next_version("1.9.2", []) == "1.9.2"
assert next_version("1.9.2", ["v1.9.1"]) == "1.9.2"                      # bumped by hand: use it
assert next_version("1.9.2", ["v1.9.1", "v1.9.2"]) == "1.9.3"            # already released: go up
assert next_version("1.9.2", ["v1.9.2", "v1.9.10"]) == "1.9.11"          # compared as numbers, not text
assert next_version("2.0.0", ["v1.9.10", "nightly"]) == "2.0.0"
print("OK")
