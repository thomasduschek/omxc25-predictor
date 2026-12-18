from pathlib import Path

import yaml


def test_oam_workflow_uses_selected_session_and_remains_report_only():
    root = Path(__file__).resolve().parents[1]
    workflow = yaml.safe_load(
        (root / ".github/workflows/update_market_data.yml").read_text()
    )
    steps = workflow["jobs"]["update-data"]["steps"]
    oam = next(step for step in steps if step.get("id") == "oam_report")
    assert '--as-of "${{ steps.run_session.outputs.as_of }}"' in oam["run"]
    assert "--baseline-db db/omxc25.duckdb" in oam["run"]
    assert oam["continue-on-error"] is True
    assert "--commit" not in oam["run"]
    free_float = next(step for step in steps if step.get("id") == "free_float_update")
    assert free_float["run"] == (
        'python -m src.update_daily_free_float --commit '
        '--as-of "${{ steps.run_session.outputs.as_of }}"'
    )
