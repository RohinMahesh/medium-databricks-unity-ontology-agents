from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from statistics import mean
from time import perf_counter
from typing import Any, TypedDict

from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import DatabricksError, OperationFailed

from medium_databricks_unity_ontology_agents.utils.constants import DATABRICKS_TIMEOUT


@dataclass(frozen=True, kw_only=True)
class BenchmarkCase:
    """Local scoring metadata. Text targets specify the expected clarification."""

    case_id: str
    category: str
    expected: Decimal | str


class AgentSummary(TypedDict):
    """Scores for one agent across all questions and repetitions."""

    attempts: int
    correct: int
    accuracy: float
    value_accuracy: float | None
    mean_latency_seconds: float | None
    consistency: float | None
    errors: int
    by_category: dict[str, dict[str, int | float]]


class EvaluationReport(TypedDict):
    """JSON report with the agent IDs, aggregate scores and individual attempts."""

    agents: dict[str, str]
    summary: dict[str, AgentSummary]
    results: list[dict[str, Any]]


@dataclass(kw_only=True)
class GenieEvaluation:
    """
    Compare numeric answers and clarification behavior from two agents using independent conversations.

    :param ws_client: the workspace client used for both agents
    :param raw_id: the Genie agent ID for the raw table
    :param metric_id: the Genie agent ID for the metric view
    :param repetitions: number of attempts per question for each agent
    """

    ws_client: WorkspaceClient
    raw_id: str
    metric_id: str
    repetitions: int = 1

    def __post_init__(self) -> None:
        """Require distinct agents and at least one trial per question."""
        if not self.raw_id or not self.metric_id or self.raw_id == self.metric_id:
            raise ValueError("Two distinct Genie agent IDs are required")
        if self.repetitions < 1:
            raise ValueError("Repetitions must be positive")

    def _ask(self, agent_id: str, question: str) -> dict[str, Any]:
        """
        Ask one question and retrieve the result of the SQL executed by Genie.

        :param agent_id: the Genie ID accepted as space_id by the SDK
        :param question: the question text without the expected answer
        :returns: conversation details and either a scalar result or a failure status
        """
        # Start fresh so earlier answers cannot influence subsequent trials.
        genie = self.ws_client.genie
        message = genie.start_conversation_and_wait(
            space_id=agent_id,
            content=question,
            timeout=timedelta(seconds=DATABRICKS_TIMEOUT),
        )
        attachments = message.attachments or []
        queries = [a for a in attachments if a.query]
        # Preserve text and SQL for review even when the answer cannot be scored.
        response: dict[str, Any] = {
            "conversation_id": message.conversation_id,
            "message_id": message.message_id,
            "answer": [a.text.content for a in attachments if a.text],
            "sql": [a.query.query for a in queries],
        }
        if len(queries) != 1:
            return {
                **response,
                "status": "no_query" if not queries else "multiple_queries",
            }

        # Fetch the existing result by attachment ID to avoid rerunning generated SQL.
        statement = genie.get_message_attachment_query_result(
            space_id=agent_id,
            conversation_id=message.conversation_id,
            message_id=message.message_id,
            attachment_id=queries[0].attachment_id,
        ).statement_response
        if not statement or not statement.result:
            return {**response, "status": "result_unavailable"}
        rows = statement.result.data_array or []
        # A single visible row may be the first chunk of a larger result.
        manifest = statement.manifest
        if (
            len(rows) != 1
            or len(rows[0]) != 1
            or (
                manifest
                and (manifest.truncated or manifest.total_row_count not in (None, 1))
            )
        ):
            return {**response, "status": "non_scalar"}
        return {**response, "value": rows[0][0]}

    def _score(self, response: dict[str, Any], expected: Decimal | str) -> str:
        """
        Grade an executed result or an explicit request for a missing definition.

        :param response: recorded Genie text, SQL and result metadata
        :param expected: numeric answer or a clarification request for an undefined term
        :returns: outcome label for one attempt
        """
        if isinstance(expected, str):
            # Require the shared prompt's explicit clarification format, without SQL.
            text = " ".join(
                part.strip() for part in response.get("answer", []) if part
            ).strip()
            if (
                response.get("status") == "no_query"
                and not response.get("sql")
                and text.casefold() == expected.casefold()
            ):
                return "correct"
            return response.get("status", "incorrect")
        if "value" not in response:
            return response["status"]
        try:
            value = Decimal(str(response["value"]))
        except InvalidOperation:
            return "non_numeric"
        if not value.is_finite():
            return "non_numeric"
        return "correct" if value == expected else "incorrect"

    def run(self, cases: dict[str, BenchmarkCase | Decimal]) -> EvaluationReport:
        """
        Compare both agents against the same local answer key.

        :param cases: questions mapped to scoring metadata or legacy numeric values
        :returns: per-agent scores and the evidence for each attempt
        :raises ValueError: if the answer key is empty
        """
        if not cases:
            raise ValueError("Provide at least one benchmark question")
        agents = {"raw": self.raw_id, "metric": self.metric_id}
        results: list[dict[str, Any]] = []
        for index, (question, case) in enumerate(cases.items()):
            if not isinstance(case, BenchmarkCase):
                case = BenchmarkCase(
                    case_id=str(index + 1), category="numeric", expected=case
                )
            for trial in range(self.repetitions):
                # Alternate which agent goes first to balance timing effects.
                order = list(agents)
                if (index + trial) % 2:
                    order.reverse()
                for label in order:
                    row: dict[str, Any] = {
                        "agent": label,
                        "trial": trial + 1,
                        "question": question,
                        "case_id": case.case_id,
                        "category": case.category,
                        "expected": str(case.expected),
                    }
                    start = perf_counter()
                    try:
                        row.update(self._ask(agent_id=agents[label], question=question))
                        row["seconds"] = round(perf_counter() - start, 3)
                        row["status"] = self._score(
                            response=row, expected=case.expected
                        )
                    except (DatabricksError, OperationFailed, TimeoutError) as exc:
                        # Keep failed attempts in the denominator and continue the comparison.
                        row.update(status="error", error=str(exc))
                        row["seconds"] = round(perf_counter() - start, 3)
                    results.append(row)

        summary: dict[str, AgentSummary] = {}
        for label in agents:
            attempts = [r for r in results if r["agent"] == label]
            correct = sum(r["status"] == "correct" for r in attempts)
            # Report category accuracy separately so simple counts cannot mask
            # a gap in business vocabulary or an unsupported numeric guess.
            breakdown = {}
            for category in sorted({r["category"] for r in attempts}):
                subset = [r for r in attempts if r["category"] == category]
                hits = sum(r["status"] == "correct" for r in subset)
                breakdown[category] = {
                    "attempts": len(subset),
                    "correct": hits,
                    "accuracy": hits / len(subset),
                }

            # Measure numeric repeatability independently of clarification format.
            numeric = {r["question"] for r in attempts if r["category"] != "undefined"}
            consistent = 0
            if self.repetitions > 1:
                for question in numeric:
                    values = [
                        Decimal(str(r["value"]))
                        for r in attempts
                        if r["question"] == question
                        and r["status"] in ("correct", "incorrect")
                    ]
                    if len(values) == self.repetitions and len(set(values)) == 1:
                        consistent += 1
            numeric_attempts = [r for r in attempts if r["category"] != "undefined"]
            times = [r["seconds"] for r in attempts if r["status"] != "error"]
            summary[label] = {
                "value_accuracy": (
                    mean(r["status"] == "correct" for r in numeric_attempts)
                    if numeric_attempts
                    else None
                ),
                "mean_latency_seconds": round(mean(times), 3) if times else None,
                "consistency": (
                    consistent / len(numeric)
                    if self.repetitions > 1 and numeric
                    else None
                ),
                "by_category": breakdown,
                "attempts": len(attempts),
                "correct": correct,
                "accuracy": correct / len(attempts),
                "errors": sum(
                    r["status"] in ("error", "result_unavailable") for r in attempts
                ),
            }
        return {
            "agents": agents,
            "summary": summary,
            "results": results,
        }
