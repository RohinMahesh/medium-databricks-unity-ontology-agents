import csv
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

import pytest

from medium_databricks_unity_ontology_agents.orchestration import benchmark
from medium_databricks_unity_ontology_agents.orchestration.benchmark import (
    BENCHMARK_CASES,
    GenieBenchmark,
)
from medium_databricks_unity_ontology_agents.orchestration.evaluation import (
    BenchmarkCase,
)
from medium_databricks_unity_ontology_agents.utils.file_paths import (
    GENIE_METRIC_AGENT_TABLES,
    GENIE_RAW_AGENT_TABLES,
)


@pytest.fixture
def runner(monkeypatch, tmp_path, ws_client):
    monkeypatch.setattr(benchmark, "REPORTS_DIR", tmp_path)
    raw = Mock(ws_client=ws_client, tables=GENIE_RAW_AGENT_TABLES)
    metric = Mock(ws_client=ws_client, tables=GENIE_METRIC_AGENT_TABLES)
    raw.get_verified_agent_id.return_value = "raw-id"
    metric.get_verified_agent_id.return_value = "metric-id"
    return GenieBenchmark(raw_agent=raw, metric_agent=metric)


@pytest.fixture
def ask_agent(monkeypatch):
    ask = Mock(
        return_value={
            "answer": ["The count is 1."],
            "value": "1",
            "sql": ["SELECT 1"],
            "tools": ["search"],
        }
    )
    monkeypatch.setattr(benchmark.GenieEvaluation, "_ask_agent", ask)
    return ask


@pytest.mark.parametrize(
    "suffix,content,expected",
    [
        (
            "csv",
            '\ufeffcase_id,question,expected\nS01,"How many, total?",123.50\n',
            {
                "How many, total?": BenchmarkCase(
                    case_id="S01", category="numeric", expected=Decimal("123.50")
                )
            },
        ),
        (
            "csv",
            "question,expected\nCount?,0\n",
            {
                "Count?": BenchmarkCase(
                    case_id="1", category="numeric", expected=Decimal(0)
                )
            },
        ),
        (
            "json",
            '{"Count?": 2}',
            {
                "Count?": BenchmarkCase(
                    case_id="1", category="numeric", expected=Decimal(2)
                )
            },
        ),
        (
            "csv",
            "case_id,category,question,expected\nU01,undefined,How many?,Please define Velvet Circle?",
            {
                "How many?": BenchmarkCase(
                    case_id="U01",
                    category="undefined",
                    expected="Please define Velvet Circle?",
                )
            },
        ),
        ("csv", "case_id,category,question,expected\nU01,undefined,How many?,5", None),
        ("csv", "case_id,question,expected\nA,Count?,1\nA,Spend?,2", None),
        ("json", "[]", None),
        ("csv", "question,expected\n", None),
        ("csv", "table_name,column_name\nt,abc", None),
        ("csv", "question,expected\nHow many?,\n", None),
        ("csv", "question,expected\nHow many?,NaN\n", None),
        ("csv", "question,expected\nHow many?,1\nHow many?,2", None),
    ],
)
def test_load_cases(
    runner,
    tmp_path: Path,
    suffix: str,
    content: str,
    expected: dict[str, BenchmarkCase] | None,
) -> None:
    path = tmp_path / f"answers.{suffix}"
    path.write_text(content, encoding="utf-8")
    runner.cases = path
    if expected is None:
        with pytest.raises(ValueError):
            runner.load_cases()
    else:
        assert runner.load_cases() == expected


@pytest.mark.parametrize(
    "scenario, repetitions, tracked, error, message",
    [
        ("default", 1, True, None, None),
        ("custom", 2, True, None, None),
        ("custom", 1, False, None, None),
        ("existing", 1, True, FileExistsError, "Report already exists"),
        ("invalid", 0, True, ValueError, "Repetitions must be positive"),
        ("incomplete", 1, True, ValueError, "Invalid reference answer"),
    ],
)
def test_run(
    runner, ask_agent, tmp_path, scenario, repetitions, tracked, error, message
):
    tracker = Mock()
    runner.tracker = tracker if tracked else None
    runner.repetitions = repetitions
    agents = (runner.raw_agent, runner.metric_agent)
    output = tmp_path / "custom.json"

    if scenario != "default":
        runner.output = output
        runner.cases = tmp_path / "cases.csv"
        answer = "" if scenario == "incomplete" else "1"
        runner.cases.write_text(
            f"question,expected\nCount?,{answer}\n", encoding="utf-8"
        )
    if scenario == "existing":
        output.write_text("existing", encoding="utf-8")

    if error:
        with pytest.raises(error, match=message):
            runner.run()
        if scenario == "existing":
            assert output.read_text(encoding="utf-8") == "existing"
        else:
            assert not output.exists()
        for agent in agents:
            agent.get_verified_agent_id.assert_not_called()
        ask_agent.assert_not_called()
        tracker.log_report.assert_not_called()
        return

    report, path = runner.run()
    assert json.loads(path.read_text(encoding="utf-8")) == report
    assert report["agents"] == {"raw": "raw-id", "metric": "metric-id"}
    assert report["sources"] == {
        "raw": GENIE_RAW_AGENT_TABLES,
        "metric": GENIE_METRIC_AGENT_TABLES,
    }
    if scenario == "default":
        assert runner.cases == BENCHMARK_CASES
        assert path == tmp_path / f"benchmark-{report['started_utc']}.json"
        with BENCHMARK_CASES.open(encoding="utf-8-sig") as stream:
            counts = Counter(row["category"] for row in csv.DictReader(stream))
    else:
        assert path == output
        counts = {"numeric": 1}
        for summary in report["summary"].values():
            assert summary["correct"] == repetitions

    assert report["category_counts"] == counts
    assert (
        ask_agent.call_count
        == len(report["results"])
        == 2 * repetitions * sum(counts.values())
    )
    for row in report["results"]:
        assert row["answer"] == ["The count is 1."]
        assert row["sql"] == ["SELECT 1"]
        assert row["tools"] == ["search"]
    for summary in report["summary"].values():
        assert summary["mean_latency_seconds"] >= 0
    for agent in agents:
        agent.get_verified_agent_id.assert_called_once_with()
        agent.create.assert_not_called()
    runner.raw_agent.ws_client.serving_endpoints.query.assert_not_called()
    if tracked:
        tracker.log_report.assert_called_once_with(report=report, path=path)
