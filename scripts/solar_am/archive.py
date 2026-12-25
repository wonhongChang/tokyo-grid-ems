"""Only read named, sealed, same-repository solar artifacts. No publisher credentials."""
from datetime import timedelta
from hashlib import sha256
import io
import json
import os
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request
from zipfile import ZipFile

from . import code_hash, moment, verified


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _get(path):
    request = Request("https://api.github.com/repos/" + os.environ["GITHUB_REPOSITORY"] +
                      "/actions/artifacts" + path, headers={
                          "Authorization": "Bearer " + os.environ["GH_TOKEN"],
                          "Accept": "application/vnd.github+json"})
    return build_opener(NoRedirect()).open(request, timeout=10)


def items(name):
    with _get("?" + urlencode(dict(name=name, per_page=100))) as response:
        doc = json.load(response)
    if len(doc["artifacts"]) != doc["total_count"]:
        raise ValueError("partial index")
    repo = int(os.environ["GITHUB_REPOSITORY_ID"])
    for a in sorted(doc["artifacts"], key=lambda a: (a["created_at"], a["id"])):
        run = a.get("workflow_run") or {}
        if (not a["expired"] and a["name"] == name and run.get("head_branch") == "main"
                and run.get("repository_id") == run.get("head_repository_id") == repo):
            yield a


def unpack(a, data):
    if (len(data) > 512_000 or a["digest"] != "sha256:" + sha256(data).hexdigest()):
        raise ValueError("artifact digest")
    with ZipFile(io.BytesIO(data)) as z:
        if z.namelist() != ["receipt.json"] or z.infolist()[0].file_size > 1_500_000:
            raise ValueError("archive layout")
        record = verified(json.loads(z.read("receipt.json")))
    if (record["code"] != code_hash() or record["run"] != str(a["workflow_run"]["id"])
            or record["commit"] != a["workflow_run"]["head_sha"]):
        raise ValueError("unmatched run")
    return record


def download(a):
    # Never forward a repository token to the signed storage URL or log that URL.
    try:
        with _get(f"/{int(a['id'])}/zip"):
            raise ValueError("expected redirect")
    except HTTPError as exc:
        if exc.code != 302:
            raise
        url = exc.headers["Location"]
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.username or parts.port
            or not parts.hostname.endswith((".blob.core.windows.net", ".actions.githubusercontent.com"))):
        raise ValueError("unexpected store")
    with build_opener(NoRedirect()).open(url, timeout=12) as r:
        data = r.read(512_001)
    return unpack(a, data)


def stored(a):
    return max(moment(a[k]) for k in ("created_at", "updated_at")) + timedelta(seconds=1)


def weather_name(day, cycle):
    return f"solar-am-gfs-{day}-{cycle:02d}"


def weather(day, cutoff):
    receipts = {}
    for cycle in (6, 12):
        first = next(items(weather_name(day, cycle)), None)
        if first and stored(first) <= cutoff:
            receipts[cycle] = download(first), stored(first)
    return receipts
