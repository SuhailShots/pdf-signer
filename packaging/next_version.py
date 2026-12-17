"""Pick the version the next release gets and write it into version.py (used by the GitHub build).

version.py wins when it is newer than every release tag; otherwise the newest tag's last number goes up by one.

    python packaging/next_version.py            # prints the version, using this clone's v* tags
    python packaging/next_version.py 1.9.3      # writes that version into version.py
"""
import os
import re
import subprocess
import sys

VERSION_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "version.py")
PATTERN = re.compile(r'^APP_VERSION = "([^"]+)"', re.M)


def parse(text):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text.strip())
    return tuple(int(x) for x in m.groups()) if m else None


def next_version(current, tags):
    released = [v for v in map(parse, tags) if v]
    mine = parse(current)
    if not released or mine > max(released):
        return current
    major, minor, patch = max(released)
    return f"{major}.{minor}.{patch + 1}"


if __name__ == "__main__":
    with open(VERSION_FILE, encoding="utf-8") as f:
        source = f.read()
    if len(sys.argv) > 1:
        assert parse(sys.argv[1]), f"not a version: {sys.argv[1]}"
        with open(VERSION_FILE, "w", encoding="utf-8", newline="\n") as f:
            f.write(PATTERN.sub(f'APP_VERSION = "{sys.argv[1]}"', source, count=1))
    else:
        tags = subprocess.run(["git", "tag", "-l", "v*"], capture_output=True, text=True, check=True).stdout.split()
        print(next_version(PATTERN.search(source).group(1), tags))
