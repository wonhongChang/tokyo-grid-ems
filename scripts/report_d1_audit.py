"""Render the Actions summary; a successful audit is not a successful trial."""
import json
import sys
from pathlib import Path


def report(scores):
    assessment = scores["assessment"]
    dates = scores["dates"]
    # These states mean we could not compare the intended policies, not that one lost.
    invalid = [r for r in dates if r["state"] in {"routing_mismatch", "no_trial_exposure"}]
    alerts = assessment["alerts"]
    if invalid:
        title = "Evidence check failed"
    elif alerts:
        title = "Review required (audit completed)"
    else:
        title = "Audit completed"
    print(f"## D-1 limited release: {title}\n")
    print(f"Assessment: `{assessment['state']}` · Next decision: `{assessment['recommendation']}`\n")
    if alerts:
        print("**Findings** (numeric labels are thresholds crossed, not measured changes):\n")
        for day, reason in alerts:
            print(f"- {day}: {reason}")
        print()
    print("| Target (JST) | Evidence status |\n|---|---|")
    for row in dates:
        print(f"| {row['date']} | `{row['state']}` |")
    print("\nFull paired scores: `d1-trial-scores` artifact. This audit does not change publishing.")
    return 1 if invalid else 0


if __name__ == "__main__":
    sys.exit(report(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))))
