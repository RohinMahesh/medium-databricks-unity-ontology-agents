import csv
import json
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from medium_databricks_unity_ontology_agents.orchestration.evaluation import (
    BenchmarkCase,
    EvaluationReport,
    GenieEvaluation,
)
from medium_databricks_unity_ontology_agents.orchestration.tracking import MlflowTracker
from medium_databricks_unity_ontology_agents.specs.agents import GenieAgentSpec
from medium_databricks_unity_ontology_agents.utils.file_paths import (
    BENCHMARK_CASES,
    REPORTS_DIR,
)


class BenchmarkReport(EvaluationReport):
    """
    Evaluation results with the data sources and start time for this run

    :param category_counts: the counts for the golden dataset
    :param sources: the sources for the evaluation
    :param started_utc: the watermark for the benchmark report
    """

    category_counts: dict[str, int]
    sources: dict[str, list[str]]
    started_utc: str


@dataclass(kw_only=True)
class GenieBenchmark:
    """
    Runs the same answer key against the deployed raw and metric view agents

    :param raw_agent: the deployed raw table agent specification
    :param metric_agent: the deployed metric view agent specification
    :param cases: CSV or JSON answer key
    :param repetitions: number of independent conversations per question per agent
    :param output: optional report path, defaulting to a timestamped file in 'reports/'
    :param tracker: optional MLflow tracker that logs the finished report
    """

    raw_agent: GenieAgentSpec
    metric_agent: GenieAgentSpec
    cases: Path = BENCHMARK_CASES
    repetitions: int = 1
    output: Path | None = None
    tracker: MlflowTracker | None = None

    def load_cases(self) -> dict[str, BenchmarkCase]:
        """
        Reads the test cases and retain case identifiers for paired comparisons

        :returns: questions mapped to local scoring metadata
        :raises ValueError: if questions, IDs or reference values are invalid
        """

        # Read the test cases
        with self.cases.open(encoding="utf-8-sig", newline="") as stream:
            if self.cases.suffix.lower() == ".json":
                data = json.load(stream, parse_float=Decimal)
                if not isinstance(data, dict):
                    raise ValueError("Expected a JSON question-to-answer mapping")
                rows = [
                    {"question": _question, "expected": _value}
                    for _question, _value in data.items()
                ]
            else:
                reader = csv.DictReader(stream)
                if not {"question", "expected"}.issubset(reader.fieldnames or []):
                    raise ValueError(
                        "Export benchmark.sql with question and expected headers"
                    )
                rows = list(reader)

        # Retain case identifiers
        cases: dict[str, BenchmarkCase] = {}
        ids: set[str] = set()

        for index, row in enumerate(rows, 1):
            # Default the ID to the row number and the category to numeric when the columns are absent
            _question = (row["question"] or "").strip()
            _case_id = (row.get("case_id") or str(index)).strip()
            _category = (row.get("category") or "numeric").strip()

            # Reject blank or repeated questions and IDs so every case is scored once
            if not _question or _question in cases or not _case_id or _case_id in ids:
                raise ValueError(f"Missing or duplicate question or ID: {_case_id}")

            ids.add(_case_id)
            answer = row["expected"]

            # Undefined terms expect the exact clarification request "Please define <term>?"
            if _category == "undefined":
                if (
                    not answer
                    or not answer.startswith("Please define ")
                    or not answer.endswith("?")
                ):
                    raise ValueError(f"Expected clarification question for {_case_id}")
                value = answer
            else:
                # Every other category expects a finite number, parsed as a Decimal for exact comparison
                try:
                    value = Decimal(str(answer))
                except InvalidOperation as exc:
                    raise ValueError(
                        f"Invalid reference answer for {_question}"
                    ) from exc
                if not value.is_finite():
                    raise ValueError(f"Invalid reference answer for {_question}")

            # Key each case by its question text, which is what gets sent to Genie
            cases[_question] = BenchmarkCase(
                case_id=_case_id, category=_category, expected=value
            )

        # An answer key with no rows would produce an empty comparison
        if not cases:
            raise ValueError(
                "Empty benchmark. Check source rows and dimension key uniqueness."
            )
        return cases

    def run(self) -> tuple[BenchmarkReport, Path]:
        """
        Validates the inputs, resolve both agents, score their answers and save the report

        :returns: the report and its local file path
        :raises FileExistsError: if the destination already exists
        :raises ValueError: if the inputs or deployed agent settings are invalid
        """
        if self.repetitions < 1:
            raise ValueError("Repetitions must be positive")

        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        output = self.output or REPORTS_DIR / f"benchmark-{timestamp}.json"

        if output.exists():
            raise FileExistsError(f"Report already exists: {output}")

        # Validate the local export before making any Databricks requests
        questions = self.load_cases()
        output.parent.mkdir(parents=True, exist_ok=True)

        # Resolve the existing agents without creating or changing workspace assets
        raw_id = self.raw_agent.get_verified_agent_id()
        metric_id = self.metric_agent.get_verified_agent_id()
        evaluation = GenieEvaluation(
            ws_client=self.raw_agent.ws_client,
            raw_id=raw_id,
            metric_id=metric_id,
            repetitions=self.repetitions,
        )

        # Construct report
        report: BenchmarkReport = {
            **evaluation.run(cases=questions),
            # Count each question once, regardless of repetitions or agent count
            "category_counts": dict(
                Counter(case.category for case in questions.values())
            ),
            "sources": {
                "raw": self.raw_agent.tables,
                "metric": self.metric_agent.tables,
            },
            "started_utc": timestamp,
        }

        # Write report
        with output.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2)
        if self.tracker is not None:
            self.tracker.log_report(report=report, path=output)

        return report, output
