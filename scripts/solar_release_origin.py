"""Find a published SHA by its existing successful Pages receipt, never by branch tip."""
import json
import os
from pathlib import Path
import re
import sys
from urllib.request import Request, build_opener

from scripts.solar_am.archive import NoRedirect

PUBLISHERS = {
    "Deploy Only": ".github/workflows/deploy.yml",
    "Intraday Update": ".github/workflows/intraday.yml",
    "Manual ETL + Deploy": ".github/workflows/etl.yml",
}


def resolve(run, repo, repo_id, revision, get):
    if (not re.fullmatch(r"[0-9a-f]{40}", revision)
            or run["head_sha"] != revision or run["head_branch"] != "main"
            or run["repository"]["id"] != repo_id or run["head_repository"]["id"] != repo_id
            or run["event"] not in {"workflow_dispatch", "schedule"} or run["run_attempt"] != 1
            or run["conclusion"] != "success" or run["name"] not in PUBLISHERS
            or run["path"] != PUBLISHERS[run["name"]]):
        raise ValueError("untrusted source run")
    target = f"https://github.com/{repo}/actions/runs/{int(run['id'])}"
    # A following writer may have advanced data before this detached observer starts.
    # A release of some other revision must never substitute for the parent.
    for commit in get("commits?sha=data&per_page=3")[:3]:
        oid = commit["sha"]
        if not re.fullmatch(r"[0-9a-f]{40}", oid):
            raise ValueError("malformed SHA")
        for status in get("commits/" + oid + "/statuses"):
            if (status["context"] == "tgems/pages-release" and status["state"] == "success"
                    and status["description"] == "code:" + revision
                    and status["target_url"] == target and status.get("sha", oid) == oid):
                return oid
    raise ValueError("no matching Pages receipt")


def main():
    repo = os.environ["GITHUB_REPOSITORY"]
    if os.environ["GITHUB_EVENT_NAME"] != "workflow_run" or os.environ["GITHUB_REF"] != "refs/heads/main":
        raise ValueError("not an observer")
    parent = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())["workflow_run"]

    def get(path):
        request = Request("https://api.github.com/repos/" + repo + "/" + path, headers={
            "Authorization": "Bearer " + os.environ["GH_TOKEN"], "Accept": "application/vnd.github+json"})
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            return json.load(response)

    sha = resolve(parent, repo, int(os.environ["GITHUB_REPOSITORY_ID"]), os.environ["GITHUB_SHA"], get)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as output:
        print("sha=" + sha, file=output)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"::warning::No verified solar release origin ({type(exc).__name__}). Count as fallback.")
        sys.exit(1)
