from datetime import timedelta
import json

from scripts import hourly_level_monitor as monitor
from tests.test_hourly_level_release import DAY, T, fixture, h, delivery, write


def test_latest_issue_and_unserved_targets(tmp_path):
    n,a,s,c,w=fixture()
    folder=tmp_path/delivery.DIR/DAY
    write(tmp_path/".etl_state.json",dict(okDates=[DAY]))
    for i in (0,1):
        t=T+timedelta(seconds=i)
        s.update(generatedAt=t.isoformat())
        if i:
            s.pop("subhourObservation")
        record=h.seal(tmp_path,n,a,s,c,clock=lambda:t,level=True,weather=w)
        data=json.loads(record.read_bytes())
        key=data["sha256"]
        write(folder/f"proof-{key}.json",dict(id=key,data="c"*40,dataSeenAt=t.isoformat()))
        write(folder/f"attempt-{i}.json",dict(issueId=key,levelIdentity=delivery.LEVEL,
                                            runAt=t.isoformat(),targetStart=data["record"]["targetStart"]))
    write(folder/"attempt-missed.json",dict(issueId=None,levelIdentity=delivery.LEVEL,
          runAt=DAY+"T08:35:00+09:00",targetStart=DAY+"T09:00:00+09:00"))
    write(tmp_path/"actual"/f"{DAY}.json",dict(a,series=[dict(ts=data["record"]["targetStart"],actualMw=31000)]))
    result=monitor.audit(tmp_path,T+timedelta(hours=17),start=T.date())
    assert result["issuedRate"]==2/3 and result["fallbackRate"]==.5
    assert result["allIssuedFinal"]["n"]==1 and result["levelOnly"]["n"]==0
    assert result["allIssuedFinal"]["legacy"]==result["allIssuedFinal"]["served"]
    assert result["verifiedSlotRate"]==1/len(monitor.SLOTS)
    assert result["revision"]["n"]==1 and result["legacyRevision"]["mean"]==0
    assert result["action"]=="pending" and result["delayCount"]==1
    json.dumps(result,allow_nan=False)


def test_rollback_requires_persistence_or_multiple_extremes():
    days={monitor.START+timedelta(days=i) for i in range(7)}
    rows=[dict(date=str(d),y=30000,legacy=30500,served=30500,champion=29000) for d in sorted(days) for _ in range(6)]
    assert monitor.alert(rows[:-4],days)=="pending"
    assert monitor.alert(rows,days)=="monitor"
    for r in rows[:6]:
        r["served"]=32100
    assert monitor.alert(rows,days)=="monitor"
    rows[6]["served"]=32100
    assert monitor.alert(rows,days)=="rollback_tail"
    for r in rows[:24]:
        r["served"]=30600
    assert monitor.alert(rows,days)=="rollback_sustained"
