from pathlib import Path
import yaml
from datetime import datetime
from scripts import hosted_preview as h


def test_hosted_read_only():
    wf=yaml.safe_load((Path(h.sd.ROOT)/".github/workflows/sameday-gaps.yml").read_bytes())
    assert wf["permissions"]=={"contents":"read"}
    job=wf["jobs"]["preview"]
    assert "permissions" not in job
    assert "preview" in job["if"] and wf["concurrency"]["group"]!="pages"
    assert job["steps"][-1]["with"]["retention-days"]==90
    assert all(step.get("with",{}).get("persist-credentials") is False for step in job["steps"] if "checkout@" in step.get("uses",""))


def test_one_dated_writer_and_shared_recovery():
    wf=yaml.safe_load((Path(h.sd.ROOT)/".github/workflows/sameday-gaps.yml").read_bytes())
    jobs=wf["jobs"]
    assert set(jobs)=={"preview","publish","deliver","recover","confirm","solar-evidence"}
    observer=jobs["solar-evidence"]
    assert observer["permissions"]=={"contents":"read","actions":"read"}
    assert "needs" not in observer and "secrets" not in observer
    assert observer["uses"]=="./.github/workflows/solar-am.yml"
    assert jobs["confirm"]["permissions"]=={"contents":"read"}
    assert "concurrency" not in jobs["confirm"]
    assert {s["cron"] for s in wf[True]["schedule"]}=={"20 5 * * *","20 7,9,11,13,17,19 * * *"}
    pub=jobs["publish"]
    assert pub["needs"]=="preview" and pub["permissions"]["contents"]=="write"
    for gate in ("needs.preview.outputs.candidate", "github.event.schedule == '20 5 * * *'",
                 "TGEMS_GAP14_DATE", "TGEMS_WRITER_FENCING_CONFIRMED", "TGEMS_PAGES_RECOVERY"):
        assert gate in pub["if"]
    for name in ("deliver","recover"):
        assert jobs[name]["uses"]=="./.github/workflows/pages-recovery.yml"
        assert jobs[name]["permissions"]["contents"]=="read"
        assert jobs[name]["concurrency"]==pub["concurrency"]==dict(group="pages",queue="max",**{"cancel-in-progress":False})
    assert "needs.deliver.result == 'failure'" in jobs["recover"]["if"]
    assert [jobs[k]["with"]["release_leg"] for k in ("deliver","recover")]==["recovery","recovery-retry"]


def test_off_slot_does_not_contact_provider(monkeypatch,tmp_path):
    for k,v in (("GITHUB_SHA","1"*40),("GITHUB_RUN_ID","1"),("GITHUB_RUN_ATTEMPT","1")):monkeypatch.setenv(k,v)
    monkeypatch.setattr(h.sd,"git",lambda *a:"2"*40)
    monkeypatch.setattr(h,"now",lambda:datetime(2026,11,28,17,0,tzinfo=h.sd.src.JST))
    monkeypatch.setattr(h.sd.src,"fetch_csv",lambda:1/0)
    h.run(tmp_path/"base",tmp_path/"out")
    assert h.sd.read(tmp_path/"out"/"evidence.json")["status"]=="expired_slot"
