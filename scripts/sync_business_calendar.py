"""Windows overlay: read only validated YAML blobs, never check out or execute fetched code."""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from python.forecast import business_calendar as bc


def git(*args):
    return subprocess.check_output(["git", *args], timeout=25,
                                   env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})


def sync(dest: Path, sha: str):
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("invalid calendar ref")
    files = {}
    tree = git("ls-tree", "-r", sha, "--", "config/calendars").decode().splitlines()
    for entry in tree:
        mode, kind, oid, path = entry.split()
        if (mode != "100644" or kind != "blob"
                or not re.fullmatch(r"config/calendars/[0-9]{4}\.yaml", path)):
            raise ValueError("unexpected calendar file")
        files[path.split("/")[-1]] = git("cat-file", "blob", oid)
    cal = bc.parse(files)
    release = dest / cal.version
    if not release.exists():
        dest.mkdir(exist_ok=True, parents=True)
        # Inherit the release directory ACL: private mkdtemp ACLs on Windows
        # deny Docker Desktop access even for read-only, public calendar YAML.
        staging = dest / ("validation-" + uuid.uuid4().hex)
        staging.mkdir()
        for name, content in files.items():
            (staging / name).write_bytes(content)
        staging.rename(release)
    if bc.load(release).version != cal.version:
        raise ValueError("calendar cache mismatch")
    return release.resolve()


if __name__ == "__main__":
    ref = git("ls-remote", "--exit-code", "origin", "refs/heads/main").decode().split()[0]
    if not re.fullmatch(r"[0-9a-f]{40}", ref):
        raise ValueError("invalid main ref")
    git("fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "--refmap=", "origin", ref)
    print(sync(Path(sys.argv[1]), ref).name)
