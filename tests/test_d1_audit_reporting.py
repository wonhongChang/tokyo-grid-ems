import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.report_d1_audit import report


@pytest.mark.parametrize("states,alerts,expected", [
    (["scored", "before_issue_window"], [["2026-11-30", "16to18 MAE +5%"]], 0),
    (["awaiting_finalized_24h"], [], 0),
    (["no_issues"], [], 0),
    (["scored"], [], 0),
    (["routing_mismatch"], [["2026-11-30", "routing_mismatch"]], 1),
    (["scored", "no_trial_exposure"], [["2026-11-30", "last MAE +5%"],
                                      ["2026-12-03", "no_trial_exposure"]], 1),
])
def test_summary_distinguishes_execution_from_trial_outcome(states, alerts, expected, capsys):
    dates = [{"date": d, "state": s} for d, s in zip(["2026-11-30", "2026-12-03"], states)]
    result = {"dates": dates, "assessment": {
        "state": "investigate_do_not_expand" if alerts else "incomplete",
        "recommendation": "wait_for_complete_paired_evidence", "alerts": alerts,
    }}
    assert report(result) == expected
    out = capsys.readouterr().out
    assert all(row["date"] in out and row["state"] in out for row in dates)
    assert all(reason in out for _, reason in alerts)
    assert result["assessment"]["recommendation"] in out
    assert ("Evidence check failed" in out) == bool(expected)
    assert ("Review required" in out) == (bool(alerts) and not expected)


@pytest.mark.parametrize("content", [None, "{", json.dumps({"dates": []})])
def test_missing_or_broken_score_file_fails(tmp_path, content):
    path = tmp_path / "scores.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    cli = Path(__file__).resolve().parents[1] / "scripts/report_d1_audit.py"
    result = subprocess.run([sys.executable, cli, path], capture_output=True)
    assert result.returncode != 0
