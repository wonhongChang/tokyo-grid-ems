"""Optional local replay: TGEMS_GAP14_NATIVE=1, using already retained Git objects.
This is a transition check, not a reconstruction of missing weather or a score.
"""
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys

import pytest
import yaml

from python.etl import fetch_today, fetch_weather
from python.forecast import hourly_next
from scripts import gap14 as g, hourly_delivery, public_artifact_security, sameday_refresh as sd

pytestmark = pytest.mark.skipif(os.getenv("TGEMS_GAP14_NATIVE") != "1", reason="needs pinned data objects")
BASE = "cc79f479d380f693cc2a3d14a624c61733b6e9f9"
NEXT = "739109c1c34ce215f5c48c763e276a994310ef9f"
DAY, TOMORROW = "2026-12-15", "2026-12-16"
ISSUE = datetime.fromisoformat(DAY+"T14:31:00+09:00")
FOLLOW = datetime.fromisoformat(DAY+"T15:41:20+09:00")
FILES = g.paths(DAY)


def text(rows):
    def num(x, scale=1):
        return "" if x is None else str(x / scale)
    return "DATE,TIME,ACTUAL,FC,PCT,SUPPLY\n" + "".join(",".join([
        DAY.replace("-", "/"), r["ts"][11:16], num(r["actualMw"], 10), num(r["tepcoForecastMw"], 10),
        num(r["usagePct"]), num(r["supplyMw"], 10)])+"\n" for r in rows)


def checkout(root):
    # No origin, checkout in a separate temporary repository, never the user's index.
    subprocess.run(["git","init","-q","--separate-git-dir",str(root.with_suffix(".admin")),str(root)], check=True)
    sd.git(root, "config", "core.autocrlf", "false")
    sd.git(root, "checkout", "-q", "--detach", BASE)


def tree_hashes(root, sub):
    return {p.relative_to(root).as_posix():g.sha(p.read_bytes()) for p in (root/sub).rglob("*.json")}


def test_native_issue_and_followup(tmp_path, monkeypatch):
    monkeypatch.setattr(socket.socket, "connect", lambda *a:pytest.fail("network disabled"))
    monkeypatch.setenv("GIT_ALTERNATE_OBJECT_DIRECTORIES",
                       sd.git(sd.ROOT, "rev-parse", "--path-format=absolute", "--git-path", "objects"))
    env = dict(TGEMS_GAP14_DATE=DAY, GITHUB_EVENT_NAME="schedule", GITHUB_REF="refs/heads/main",
               GITHUB_RUN_ATTEMPT="1", GAP_CRON="20 5 * * *", TGEMS_EXTRA_MODE="preview",
               TGEMS_WRITER_FENCING_CONFIRMED="1", TGEMS_PAGES_RECOVERY="1", GITHUB_RUN_ID="42",
               GITHUB_SHA="c"*40)
    for key,value in env.items():
        monkeypatch.setenv(key,value)
    monkeypatch.setenv("GITHUB_OUTPUT",str(tmp_path/"output"))
    root = tmp_path/"data"
    checkout(root)
    cfg = yaml.safe_load((sd.ROOT/"config.yaml").read_bytes())
    old = g.read(root/FILES[2])
    original_actual = g.read(root/FILES[1])["series"]
    regular = json.loads(sd.git(sd.ROOT, "show", NEXT+":"+FILES[1]))["series"]
    # Substitute only the completed hour into a fixture. Never use it as an as-issued forecast.
    proxy = original_actual[:13]+regular[13:14]+original_actual[14:]
    cache = sd.rb.load_hourly_cache(root).set_index("ts")

    def refresh(probe, days):
        new = probe.set_index("ts").copy()
        cols = ["temp_c","apparent_temp_c","humidity_pct","discomfort_index","weather_source"]
        new.loc[cache.index,cols] = cache[cols]
        return new.reset_index()

    assert sd.compute(root, tmp_path/"delta", BASE, text(proxy), ISSUE, cfg,
                      refresh_weather=refresh, clock=lambda:ISSUE, prestart_only=True)=="changed"
    receipt = g.read(tmp_path/"delta"/"ops/same_day/latest.json")
    forecast = g.read(tmp_path/"delta"/FILES[2])
    assert old["series"][:15] == forecast["series"][:15] and old["series"][15:] != forecast["series"][15:]
    live = dict(schema=1,code=env["GITHUB_SHA"], data=BASE)
    after = dict(marker=live, sha256=g.sha((root/FILES[2]).read_bytes()))
    record = dict(status="changed",date=DAY,siteBefore=dict(**after,forecast=old),siteAfter=after,
                  codeSha=live["code"],baseSha=BASE,siteComparison="observed_stable",
                  run="42",receipt=receipt,preview=forecast,dataBaseline=old)
    g.package(tmp_path,record,env)
    raw = (tmp_path/"gap14.json").read_bytes()
    env["CANDIDATE_SHA"] = g.sha(raw)
    assert (tmp_path/"output").read_text().strip()=="candidate="+g.sha(raw)
    monkeypatch.setattr(g.pages,"marker",lambda:live)
    remote = tmp_path/"local.git"
    subprocess.run(["git","init","--bare","-q",str(remote)],check=True)
    # A local git receive-pack sanitizes GIT_ALTERNATE_OBJECT_DIRECTORIES.
    (remote/"objects/info/alternates").write_text(
        Path(os.environ["GIT_ALTERNATE_OBJECT_DIRECTORIES"]).as_posix(), encoding="utf8")
    sd.git(remote,"update-ref","refs/heads/data",BASE)
    sd.git(remote,"update-ref","refs/heads/main",BASE)
    sd.git(root,"remote","add","origin",str(remote))
    assert sd.git(root,"remote","get-url","--push","origin")==str(remote)
    tip = g.pages.remote_tip
    monkeypatch.setattr(g.pages,"remote_tip",lambda branch="data",cwd=None:
                        live["code"] if branch=="main" else tip(branch,cwd=cwd))
    # This local-only transport exercises the actual lease and parent checks.
    committed = g.publish(root,raw,env,clock=lambda:ISSUE)
    assert tip(cwd=root)==committed and sd.git(root,"rev-parse","HEAD^")==BASE
    assert sd.git(root,"diff","--name-only",BASE,committed)==FILES[-1]
    with pytest.raises(ValueError,match="already published"):
        g.validate(root,json.loads(raw),env,committed,ISSUE)
    assert (root/FILES[-1]).read_bytes()==raw
    env.update(GAP14_ANCHOR=committed,GAP14_DIGEST=g.sha(raw))
    # Simulate a valid 13h H1 receipt, not a new issue or a real CDN observation.
    key,r = max(hourly_delivery.records(root,DAY),key=lambda item:item[1]["issuedAt"])
    live["hourlyProofs"]=[dict(id=key,data=BASE,dataSeenAt=r["issuedAt"],targetDate=DAY)]
    with monkeypatch.context() as m:
        m.setitem(sys.modules,"hourly_delivery", hourly_delivery)
        m.setenv("RUNNER_TEMP",str(tmp_path))
        m.setattr(sys,"argv",["pages_release.py","stamp",committed])
        g.pages.marker_cache().write_text(json.dumps(live),encoding="utf8")
        for active in (True,False):
            run=tmp_path/("limited" if active else "rollback")
            release=run/"web/dist"
            m.chdir(sd.ROOT)
            if (sd.ROOT/"web/dist/index.html").exists():
                shutil.copytree(sd.ROOT/"web/dist",release)
            else:
                release.mkdir(parents=True)
                (release/"index.html").write_text("<html></html>")
            for sub in ("actual","forecast","forecast_snapshots","ops","alerts"):
                for d in (DAY,TOMORROW):
                    rel = Path(sub)/(d+".json" if sub in ("actual","forecast","alerts") else d)
                    if sub=="ops":
                        rel = Path(sub)
                    if (root/rel).is_file():
                        (release/sub).mkdir(exist_ok=True,parents=True)
                        shutil.copyfile(root/rel,release/rel)
                    elif (root/rel).is_dir() and not (release/rel).exists():
                        shutil.copytree(root/rel,release/rel)
            for f in ["status.json",".etl_state.json",".lgbm_model.pkl"]:
                shutil.copyfile(root/f,release/f)
            m.chdir(run)
            m.setenv("GAP14_DIGEST",g.sha(raw) if active else "")
            m.setenv("TGEMS_GAP14_DATE",DAY if active else "")
            if active:
                g.project(release,committed,env,ISSUE)
            g.pages.main()
            public_artifact_security.prepare(release,pages=True)
            assert not (release/".lgbm_model.pkl").exists()
            marker=g.read(release/"ops/pages_release.json")
            status=g.read(release/"status.json")
            assert ("gap14" in marker)==active and marker["data"]==committed
            if active:
                g.check_visible(env,committed,lambda path:(release/path).read_bytes())
            else:
                with pytest.raises(ValueError,match="not visible"):
                    g.check_visible(env,committed,lambda path:(release/path).read_bytes())
            assert live["hourlyProofs"][0] in marker["hourlyProofs"]
            assert status["hourlyNext"]["health"]["state"]=="issued"
            expected=forecast if active else old
            assert g.read(release/FILES[2])==expected
            assert status["today"]["forecastBuiltAt"]==expected["intervalCalibration"]["issuedAt"]
            assert g.read(release/("forecast/"+TOMORROW+".json"))==g.read(root/("forecast/"+TOMORROW+".json"))
            assert g.read(release/FILES[1])==(json.loads(raw)[FILES[1]] if active else g.read(root/FILES[1]))
    print("issued",len(raw),forecast["intervalCalibration"]["issuedAt"],"future changed",
          sum(a!=b for a,b in zip(old["series"],forecast["series"])))
    monkeypatch.setenv("TGEMS_H1_REGULAR","1")
    monkeypatch.setenv("TGEMS_H1_SETTING_JSON",'"1"')

    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):
            return FOLLOW.astimezone(tz) if tz else FOLLOW.replace(tzinfo=None)

    for module in (sd.rb,fetch_today,hourly_next):
        monkeypatch.setattr(module,"datetime",Clock)
    monkeypatch.setattr(fetch_weather,"enrich_cache_with_weather",lambda cache:cache)
    monkeypatch.setattr(sd.rb,"_extend_cache_with_forecast_weather",lambda cache,days:cache)
    for fn in ("_write_daily_operation_reports","_write_forecast_accuracy_report","_write_forecast_vintage_accuracy_report"):
        monkeypatch.setattr(sd.rb,fn,lambda *a:None)

    def offline():
        raise SystemExit(1)

    def follow(up,with_gap,failed):
        # Copy the small working set; history for native interval construction is kept in full.
        up.mkdir()
        for item in root.iterdir():
            if item.name in (".git","metrics","reports"):
                continue
            if item.is_dir():
                shutil.copytree(item,up/item.name)
            else:
                shutil.copy2(item,up/item.name)
        if not with_gap:
            (up/FILES[-1]).unlink()
        before = tree_hashes(up,"forecast_snapshots")
        frozen = (up/".etl_state.json").read_bytes()
        monkeypatch.setattr(fetch_today,"fetch_csv",offline if failed else lambda:text(regular))
        sd.rb._run_status_only(up,cfg)
        after = tree_hashes(up,"forecast_snapshots")
        assert frozen==(up/".etl_state.json").read_bytes()
        assert all(after[k]==v for k,v in before.items() if k in after and not k.endswith("index.json"))
        # Existing native policy freezes observed slots, not every elapsed slot.
        n = 13 if failed else 15
        assert g.read(up/FILES[2])["series"][:n]==old["series"][:n]
        if with_gap:
            assert (up/FILES[-1]).read_bytes()==raw
        return dict(today=g.read(up/FILES[2]),tomorrow=g.read(up/("forecast/"+TOMORROW+".json")),
                    actual=g.read(up/FILES[1]),snapshots=after,
                    h1=g.read(up/"ops/hourly-next-status.json"),h1_files=tree_hashes(up,hourly_delivery.DIR))

    for failed in (False,True):
        a,b = [follow(tmp_path/("follow-%d-%d"%(failed,flag)),flag,failed) for flag in (False,True)]
        print("fetch_failed",failed,"different",sorted(k for k in a if a[k]!=b[k]),a["h1"]["state"],b["h1"]["state"],
              "D1 changes",sum(x!=y for x,y in zip(a["tomorrow"]["series"],b["tomorrow"]["series"])),
              "changed snapshots",sum(v!=b["snapshots"].get(k) for k,v in a["snapshots"].items()))
        assert a["h1"]["state"]==("waiting" if failed else "recorded")
        assert not [k for k in a if a[k]!=b[k]]
