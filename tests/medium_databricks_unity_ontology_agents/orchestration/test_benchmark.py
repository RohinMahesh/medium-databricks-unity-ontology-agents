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
    tmp_path: Path, suffix: str, content: str, expected: dict[str, BenchmarkCase] | None
) -> None:
    path = tmp_path / f"answers.{suffix}"
    path.write_text(content, encoding="utf-8")
    runner = GenieBenchmark(raw_agent=Mock(), metric_agent=Mock(), cases=path)
    if expected is None:
        with pytest.raises(ValueError):
            runner.load_cases()
    else:
        assert runner.load_cases() == expected


@pytest.mark.parametrize(
    "scenario", ["default", "custom", "existing", "invalid", "incomplete"]
)
def test_run(monkeypatch, tmp_path, scenario):
    ws_client = Mock()
    raw = Mock(ws_client=ws_client, tables=GENIE_RAW_AGENT_TABLES)
    metric = Mock(ws_client=ws_client, tables=GENIE_METRIC_AGENT_TABLES)
    raw.get_verified_agent_id.return_value = "raw-id"
    metric.get_verified_agent_id.return_value = "metric-id"
    tracker = Mock()
    runner = GenieBenchmark(raw_agent=raw, metric_agent=metric, tracker=tracker)
    monkeypatch.setattr(benchmark, "REPORTS_DIR", tmp_path)
    ask = Mock(return_value={"value": "1", "sql": ["SELECT 1"]})
    monkeypatch.setattr(benchmark.GenieEvaluation, "_ask", ask)

    output = tmp_path / "custom.json"
    cases = tmp_path / "cases.csv"
    cases.write_text("question,expected\nCount?,1\n")
    if scenario == "existing":
        output.write_text("existing")
        runner.output = output
        with pytest.raises(FileExistsError):
            runner.run()
        assert output.read_text() == "existing"
    elif scenario == "invalid":
        runner.repetitions = 0
        with pytest.raises(ValueError, match="positive"):
            runner.run()
    elif scenario == "incomplete":
        runner.cases = cases
        cases.write_text("question,expected\nCount?,\n")
        with pytest.raises(ValueError, match="Invalid reference answer"):
            runner.run()
    else:
        if scenario == "custom":
            runner.cases = cases
            runner.output = output
            runner.repetitions = 2
        report, path = runner.run()
        assert json.loads(path.read_text()) == report
        assert report["results"][0]["sql"] == ["SELECT 1"]
        assert report["summary"]["raw"]["mean_latency_seconds"] >= 0
        ws_client.serving_endpoints.query.assert_not_called()
        assert report["sources"] == {
            "raw": GENIE_RAW_AGENT_TABLES,
            "metric": GENIE_METRIC_AGENT_TABLES,
        }
        if scenario == "default":
            assert runner.cases == BENCHMARK_CASES
            assert path.parent == tmp_path
            with BENCHMARK_CASES.open(encoding="utf-8-sig") as stream:
                counts = Counter(row["category"] for row in csv.DictReader(stream))
            assert report["category_counts"] == counts
            assert ask.call_count == 2 * sum(counts.values())
        else:
            assert path == output
            assert report["category_counts"] == {"numeric": 1}
            assert ask.call_count == 4
            assert report["summary"]["raw"]["correct"] == 2
        assert report["agents"] == {"raw": "raw-id", "metric": "metric-id"}
        tracker.log_report.assert_called_once_with(report=report, path=path)
        for spec in (raw, metric):
            spec.get_verified_agent_id.assert_called_once_with()
            spec.create.assert_not_called()
        return
    raw.get_verified_agent_id.assert_not_called()
    metric.get_verified_agent_id.assert_not_called()
    ask.assert_not_called()
    tracker.log_report.assert_not_called()


def test_run_without_tracker(monkeypatch, tmp_path):
    ws_client = Mock()
    raw = Mock(ws_client=ws_client, tables=GENIE_RAW_AGENT_TABLES)
    metric = Mock(ws_client=ws_client, tables=GENIE_METRIC_AGENT_TABLES)
    raw.get_verified_agent_id.return_value = "raw-id"
    metric.get_verified_agent_id.return_value = "metric-id"
    cases = tmp_path / "cases.csv"
    cases.write_text("question,expected\nCount?,1\n")
    monkeypatch.setattr(
        benchmark.GenieEvaluation, "_ask", Mock(return_value={"value": "1"})
    )

    report, path = GenieBenchmark(
        raw_agent=raw, metric_agent=metric, cases=cases, output=tmp_path / "out.json"
    ).run()

    assert path.exists()
    assert report["summary"]["raw"]["correct"] == 1
