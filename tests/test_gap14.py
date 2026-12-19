"""Publication is opt-in, one slot and one date. No network or production writes."""
from datetime import datetime, timedelta
import json
import sys

import pytest

from scripts import gap14 as g

DAY = "2026-12-15"
BASE = "a"*40
TIP = "b"*40
NOW = datetime.fromisoformat(DAY+"T14:32:00+09:00")
ENV = dict(TGEMS_GAP14_DATE=DAY, GITHUB_EVENT_NAME="schedule", GITHUB_REF="refs/heads/main",
           GITHUB_RUN_ATTEMPT="1", GAP_CRON="20 5 * * *", TGEMS_EXTRA_MODE="preview",
           TGEMS_WRITER_FENCING_CONFIRMED="1", TGEMS_PAGES_RECOVERY="1", GITHUB_RUN_ID="42",
           GITHUB_SHA="c"*40, GAP14_ANCHOR=TIP)


@pytest.mark.parametrize("name,value",[
    ("GITHUB_EVENT_NAME","workflow_dispatch"),("GITHUB_REF","refs/heads/test"),
    ("GITHUB_RUN_ATTEMPT","2"), ("GAP_CRON","20 7,9,11,13,17,19 * * *"),
    ("TGEMS_EXTRA_MODE","publish"),("TGEMS_WRITER_FENCING_CONFIRMED","0"),
    ("TGEMS_PAGES_RECOVERY","0"),("TGEMS_GAP14_DATE","2026-12-16"),("TGEMS_GAP14_DATE","*"),
])
def test_no_implicit_approval(name,value):
    assert g.enabled(ENV,NOW)
    missing=ENV.copy()
    missing.pop(name)
    for env in (missing,{**ENV,name:value},{**ENV,name:""}):
        assert not g.enabled(env,NOW)
        with pytest.raises(ValueError):
            g.delivery_window(env,TIP,NOW)


def test_clock_and_tip_boundaries():
    assert [h for h in range(24) if g.enabled(ENV,NOW.replace(hour=h,minute=20))]==[14]
    for minute,writer,delivery in [(19,False,False),(20,True,True),(44,True,True),
                                    (45,False,True),(54,False,True),(55,False,False)]:
        at=NOW.replace(minute=minute)
        assert g.enabled(ENV,at)==writer
        assert g.enabled(ENV,at,delivery=True)==delivery
    assert not g.enabled(ENV,NOW.replace(tzinfo=None))
    assert not g.enabled(ENV,NOW+timedelta(days=1))
    with pytest.raises(ValueError,match="superseded"):
        g.delivery_window(ENV,"d"*40,NOW)
    with pytest.raises(ValueError,match="artifact mismatch"):
        g.publish(None,b"altered",{**ENV,"CANDIDATE_SHA":"a"*64})
    with pytest.raises(ValueError,match="approval absent"):
        g.publish(None,b"test",{"CANDIDATE_SHA":g.sha(b"test")},clock=lambda:NOW)


@pytest.mark.parametrize("state",["no_change","expired_slot","changed"])
def test_no_artifact_for_unproven_or_changed_site(tmp_path,state):
    site=dict(sha256="a"*64,marker=dict(schema=1,data=BASE,code=TIP))
    g.package(tmp_path,dict(status=state,date=DAY,siteBefore=site,siteAfter=site,
                            baseSha=BASE,codeSha=ENV["GITHUB_SHA"],siteComparison="observed_stable"),ENV)
    assert not list(tmp_path.iterdir())


def build_fixture(root):
    status,actual,forecast,alerts,ledger = g.paths(DAY)
    stamp=NOW.isoformat()
    ts=lambda h: f"{DAY}T{h:02d}:00:00+09:00"
    doc=dict(date=DAY,timezone="Asia/Tokyo",availability="ok")
    def point(h):
        return dict(ts=ts(h),forecastMw=100+h,p95LowerMw=80,p99LowerMw=70,
                    p95UpperMw=140,p99UpperMw=150)
    prev=NOW.replace(hour=13).isoformat()
    model=dict(artifactSha256=g.MODEL)
    old={**doc,"series":[point(i) for i in range(24)],"model":model,
         "intervalCalibration":{"issuedAt":prev},"servingPolicyFingerprint":g.POLICY}
    old_status=dict(lastUpdatedAt=prev,today=dict(date=DAY),tomorrow=dict(date="2026-12-16"))
    obs=dict(**doc,series=[dict(ts=ts(i),actualSource="observed" if i<14 else None,
                                 actualMw=98+i if i<14 else None) for i in range(24)])
    for rel,value in [(forecast,old),(status,old_status),(actual,obs)]:
        (root/rel).parent.mkdir(exist_ok=True)
        (root/rel).write_text(json.dumps(value))
    pred={**old,"series":[point(i) for i in range(24)],
          "intervalCalibration":dict(issuedAt=stamp,preservedThroughHour=14),
          "peak":dict(at=ts(23),forecastMw=123)}
    pred["series"][15]["forecastMw"]+=1
    today=dict(date=DAY,forecastBuiltAt=stamp,peakForecastMw=123,peakForecastAt=ts(23))
    receipt=dict(run="42",code=ENV["GITHUB_SHA"],baseSha=BASE,scope="same_day_only",slot=14,
                 date=DAY,firstTargetHour=15,version=1,statusAt=stamp,receivedAt=stamp,weatherCheckedAt=stamp,
                 baselineHash=g.digest(old),forecastHash=g.digest(pred),actualHash=g.digest(obs["series"]),
                 inputKey="d"*64,model=g.MODEL,policy=g.POLICY)
    return {status:{**old_status,"today":today,"lastUpdatedAt":stamp},actual:obs,
            forecast:pred,alerts:doc,"receipt":receipt}


@pytest.mark.parametrize("bad",["started","lost","base","code","run","issue","policy","late",
                                "d1","h1","h2","tomorrow","receipt","peak","interval","traversal"])
def test_conflicts_fail_closed(tmp_path,bad):
    p=build_fixture(tmp_path)
    f=g.paths(DAY)
    assert g.validate(tmp_path,p,ENV,BASE,NOW)==f
    r=p["receipt"]
    if bad=="started":
        p[f[2]]["series"][14]["p95UpperMw"]+=1
        r["forecastHash"]=g.digest(p[f[2]])
    elif bad=="lost":
        p[f[1]]["series"][13]["actualSource"]=None
        r["actualHash"]=g.digest(p[f[1]]["series"])
    elif bad=="base": r["baseSha"]=TIP
    elif bad=="code": r["code"]=TIP
    elif bad=="run": r["run"]="999"
    elif bad=="issue": r["receivedAt"]=NOW.replace(hour=13).isoformat()
    elif bad=="policy": r["policy"]="other"
    elif bad=="late": r["statusAt"]=NOW.replace(minute=51).isoformat()
    elif bad=="d1": p["forecast/2026-12-16.json"]={}
    elif bad=="h1": p["ops/hourly-next-status.json"]={}
    elif bad=="h2": p["forecast_snapshots/"+DAY+"/index.json"]={}
    elif bad=="traversal": p["../protected.json"]={}
    elif bad=="tomorrow": p[f[0]]["tomorrow"]["date"]=DAY
    elif bad=="receipt": r["forecastHash"]="0"*64
    elif bad=="peak": p[f[0]]["today"]["peakForecastMw"]+=1
    elif bad=="interval":
        p[f[2]]["series"][15]["p95LowerMw"]=200
        r["forecastHash"]=g.digest(p[f[2]])
    with pytest.raises(ValueError):
        g.validate(tmp_path,p,ENV,BASE,NOW)
    assert not (tmp_path/f[-1]).exists()


def test_manual_rollback_requires_exact_live_pair_and_keeps_hourly_proofs(tmp_path,monkeypatch):
    p=g.pages
    env={**ENV,"GAP14_ROLLBACK":"true","GITHUB_EVENT_NAME":"workflow_dispatch",
         "RUNNER_TEMP":str(tmp_path),"GITHUB_OUTPUT":str(tmp_path/"out")}
    for k,v in env.items():
        monkeypatch.setenv(k,v)
    monkeypatch.setattr(sys,"argv",["pages_release.py","check-current",TIP])
    live=dict(schema=1,data=TIP,code=ENV["GITHUB_SHA"],gap14={"date":DAY},hourlyProofs=[{"id":"preserved"}])
    monkeypatch.setattr(p,"status_receipt",lambda *a:pytest.fail("rollback cannot dedup against itself"))
    for change in (dict(data=BASE),dict(code=BASE),dict(gap14=None)):
        monkeypatch.setattr(p,"marker",lambda:{**live,**change})
        with pytest.raises(SystemExit,match="exact live"):
            p.main()
    assert not (tmp_path/"out").exists()
    monkeypatch.setattr(p,"marker",lambda:live)
    p.main()
    assert json.loads(p.marker_cache().read_bytes())==live
    assert (tmp_path/"out").read_text().strip()=="skip=false"


def test_release_fence_rechecks_code_and_data(monkeypatch):
    p=g.pages
    monkeypatch.setattr(sys,"argv",["pages_release.py","fence-release",TIP])
    monkeypatch.setenv("GITHUB_SHA",ENV["GITHUB_SHA"])
    for data,main in [(BASE,ENV["GITHUB_SHA"]),(TIP,BASE)]:
        monkeypatch.setattr(p,"remote_tip",lambda branch="data":data if branch=="data" else main)
        with pytest.raises(SystemExit,match="stale"):
            p.main()
    monkeypatch.setattr(p,"remote_tip",lambda branch="data":TIP if branch=="data" else ENV["GITHUB_SHA"])
    p.main()


def test_visible_requires_matching_projection_and_stable_documents(tmp_path):
    package=build_fixture(tmp_path)
    raw=json.dumps(package).encode()
    env=dict(ENV,GAP14_DIGEST=g.sha(raw))
    marker=dict(schema=1,code=env["GITHUB_SHA"],data=TIP)
    path="ops/pages_release.json"
    release={k:json.dumps(v).encode() for k,v in package.items()}
    release[g.paths(DAY)[-1]]=raw
    release[path]=json.dumps(marker).encode()
    with pytest.raises(ValueError,match="not visible"):
        g.check_visible(env,TIP,release.get)
    release[path]=json.dumps(dict(marker,gap14=dict(date=DAY,sha256=g.sha(raw)))).encode()
    g.check_visible(env,TIP,release.get)
    for rel in g.paths(DAY):
        stale=dict(release)
        stale[rel]=b'{"lastUpdatedAt":null}'
        with pytest.raises(ValueError):
            g.check_visible(env,TIP,stale.get)
    changes=iter([release[path],b"{}"])
    with pytest.raises(ValueError,match="changed"):
        g.check_visible(env,TIP,lambda k:next(changes) if k==path else release[k])


def test_regular_dedup_keeps_live_supplement_without_ack(tmp_path,monkeypatch):
    p=g.pages
    for k,v in dict(ENV,RUNNER_TEMP=str(tmp_path),GITHUB_OUTPUT=str(tmp_path/"out")).items():
        monkeypatch.setenv(k,v)
    monkeypatch.delenv("GAP14_ROLLBACK",raising=False)
    monkeypatch.setattr(sys,"argv",["pages_release.py","check-current",TIP])
    monkeypatch.setattr(p,"marker",lambda:dict(schema=1,data=TIP,code=ENV["GITHUB_SHA"],gap14=dict(date=DAY)))
    monkeypatch.setattr(p,"status_receipt",lambda *a:pytest.fail("ack is not required to retain projection"))
    p.main()
    assert (tmp_path/"out").read_text().strip()=="skip=true"
