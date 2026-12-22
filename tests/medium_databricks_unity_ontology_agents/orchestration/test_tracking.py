from pathlib import Path
from unittest.mock import Mock

import pytest

from medium_databricks_unity_ontology_agents.orchestration import tracking
from medium_databricks_unity_ontology_agents.orchestration.tracking import (
    MlflowTracker,
)
from medium_databricks_unity_ontology_agents.utils.constants import (
    MLFLOW_EXPERIMENT_NAME,
)


@pytest.fixture
def report():
    summary = {
        "accuracy": 0.5,
        "value_accuracy": 0.5,
        "mean_latency_seconds": None,
        "consistency": None,
        "attempts": 2,
        "correct": 1,
        "errors": 0,
        "by_category": {"control": {"attempts": 2, "correct": 1, "accuracy": 0.5}},
    }
    return {
        "agents": {"raw": "raw-id", "metric": "metric-id"},
        "summary": {"raw": summary, "metric": summary},
        "results": [
            {
                "agent": "raw",
                "trial": 1,
                "case_id": "C01",
                "category": "control",
                "question": "Count?",
                "expected": "1",
                "status": "correct",
                "value": "1",
                "seconds": 1.5,
                "sql": ["SELECT 1", "SELECT 2"],
                "answer": [],
            },
            {
                "agent": "metric",
                "trial": 2,
                "case_id": "C01",
                "category": "control",
                "question": "Count?",
                "expected": "1",
                "status": "error",
                "error": "timeout",
            },
        ],
        "category_counts": {"control": 1},
        "sources": {"raw": ["a.b.c"], "metric": ["a.b.d"]},
        "started_utc": "20260101T000000000000Z",
    }


@pytest.fixture
def mlflow(monkeypatch):
    client = Mock()
    monkeypatch.setattr(tracking, "mlflow", client)
    client.start_run.return_value.__enter__ = Mock(return_value=Mock())
    client.start_run.return_value.__exit__ = Mock(return_value=False)
    client.start_run.return_value.__enter__.return_value.info.run_id = "run-1"
    return client


def test_build_metrics(report):
    metrics = MlflowTracker.build_metrics(report=report)

    assert metrics["raw.accuracy"] == 0.5
    assert metrics["metric.control.accuracy"] == 0.5
    assert metrics["raw.errors"] == 0.0
    assert "raw.mean_latency_seconds" not in metrics
    assert "raw.consistency" not in metrics


def test_build_table(report):
    table = MlflowTracker.build_table(report=report)

    assert {len(column) for column in table.values()} == {2}
    assert table["sql"] == ["SELECT 1\n\nSELECT 2", None]
    assert table["error"] == [None, "timeout"]
    assert table["agent"] == ["raw", "metric"]


@pytest.mark.parametrize("name", [None, "/Shared/custom"])
def test_log_report(mlflow, ws_client, report, tmp_path, name):
    ws_client.current_user.me.return_value.user_name = "me@example.com"
    path = tmp_path / "report.json"
    tracker = MlflowTracker(ws_client=ws_client, experiment_name=name)

    run_id = tracker.log_report(report=report, path=path)

    assert run_id == "run-1"
    mlflow.set_tracking_uri.assert_called_once_with("databricks")
    mlflow.set_experiment.assert_called_once_with(
        name or f"/Users/me@example.com/{MLFLOW_EXPERIMENT_NAME}"
    )
    mlflow.start_run.assert_called_once_with(
        run_name="benchmark-20260101T000000000000Z"
    )
    params = mlflow.log_params.call_args.args[0]
    assert params["repetitions"] == 2
    assert params["questions"] == 1
    assert params["raw_sources"] == "a.b.c"
    mlflow.log_metrics.assert_called_once_with(
        MlflowTracker.build_metrics(report=report)
    )
    mlflow.log_table.assert_called_once_with(
        data=MlflowTracker.build_table(report=report), artifact_file="results.json"
    )
    mlflow.log_artifact.assert_called_once_with(str(path))
    assert Path(path).parent == tmp_path
