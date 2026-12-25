from collections.abc import Iterator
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
    """
    Local scoring metadata for one benchmark question

    :param case_id: the identifier from the answer key, such as C01 or J03
    :param category: the group the question belongs to, such as control or undefined
    :param expected: the numeric answer, or the exact clarification request for an undefined term
    """

    case_id: str
    category: str
    expected: Decimal | str


class AgentSummary(TypedDict):
    """
    Scores for one agent across all questions and repetitions

    :param attempts: the number of questions asked, counting every repetition
    :param correct: the number of attempts scored as correct
    :param accuracy: the share of all attempts that were correct
    :param value_accuracy: the share of numeric attempts that were correct
    :param mean_latency_seconds: the mean response time in seconds, excluding API errors
    :param consistency: the share of numeric questions with identical values on every repetition
    :param errors: the number of attempts that failed with an API error or no retrievable result
    :param by_category: the attempts, correct count and accuracy for each question category
    """

    attempts: int
    correct: int
    accuracy: float
    value_accuracy: float | None
    mean_latency_seconds: float | None
    consistency: float | None
    errors: int
    by_category: dict[str, dict[str, int | float]]


class EvaluationReport(TypedDict):
    """
    Report with the agent IDs, aggregate scores and individual attempts

    :param agents: the Genie agent ID for each label, either raw or metric
    :param summary: the aggregate scores for each agent label
    :param results: results from one entry per attempt with the question
    """

    agents: dict[str, str]
    summary: dict[str, AgentSummary]
    results: list[dict[str, Any]]


@dataclass(kw_only=True)
class GenieEvaluation:
    """
    Compares numeric answers and clarification behavior from two agents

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
        if not self.raw_id or not self.metric_id or self.raw_id == self.metric_id:
            raise ValueError("Two distinct Genie agent IDs are required")
        if self.repetitions < 1:
            raise ValueError("Repetitions must be positive")

    @property
    def agents(self) -> dict[str, str]:
        """
        The agent IDs keyed by their label

        :returns: the raw and metric agent IDs
        """
        return {"raw": self.raw_id, "metric": self.metric_id}

    def _ask(self, agent_id: str, question: str) -> dict[str, Any]:
        """
        Ask one question and retrieve the result of the SQL executed by Genie

        :param agent_id: the Genie ID accepted as space_id by the SDK
        :param question: the question text without the expected answer
        :returns: conversation details and either a scalar result or a failure status
        """
        # Start fresh thread so earlier answers cannot influence subsequent trials
        genie = self.ws_client.genie
        message = genie.start_conversation_and_wait(
            space_id=agent_id,
            content=question,
            timeout=timedelta(seconds=DATABRICKS_TIMEOUT),
        )
        attachments = message.attachments or []
        queries = [_attachment for _attachment in attachments if _attachment.query]

        # Preserve text and SQL for review even when the answer cannot be scored
        response: dict[str, Any] = {
            "conversation_id": message.conversation_id,
            "message_id": message.message_id,
            "answer": [
                _attachment.text.content
                for _attachment in attachments
                if _attachment.text
            ],
            "sql": [_attachment.query.query for _attachment in queries],
        }
        if len(queries) != 1:
            return {
                **response,
                "status": "no_query" if not queries else "multiple_queries",
            }

        # Fetch the existing result by attachment ID to avoid rerunning generated SQL
        statement = genie.get_message_attachment_query_result(
            space_id=agent_id,
            conversation_id=message.conversation_id,
            message_id=message.message_id,
            attachment_id=queries[0].attachment_id,
        ).statement_response

        if not statement or not statement.result:
            return {**response, "status": "result_unavailable"}
        rows = statement.result.data_array or []

        # Process manifest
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
        Grade an executed result or an explicit request for a missing definition

        :param response: recorded Genie text, SQL and result metadata
        :param expected: numeric answer or a clarification request for an undefined term
        :returns: outcome label for one attempt
        """
        if isinstance(expected, str):
            # Require the shared prompt's explicit clarification format, without SQL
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

        # Return status for those responsese missing required value key
        if "value" not in response:
            return response["status"]

        # Extract value
        try:
            value = Decimal(str(response["value"]))
        except InvalidOperation:
            return "non_numeric"

        if not value.is_finite():
            return "non_numeric"
        return "correct" if value == expected else "incorrect"

    def _plan(
        self, cases: dict[str, BenchmarkCase | Decimal]
    ) -> Iterator[tuple[str, int, str, BenchmarkCase]]:
        """
        Lists every attempt in the order it will be asked

        :param cases: questions mapped to scoring metadata or legacy numeric values
        :returns: the agent label, trial number, question and case for each attempt
        """
        for index, (question, case) in enumerate(cases.items()):
            if not isinstance(case, BenchmarkCase):
                case = BenchmarkCase(
                    case_id=str(index + 1), category="numeric", expected=case
                )
            for trial in range(self.repetitions):
                # Alternate which agent goes first to balance timing effects
                labels = list(self.agents)
                if (index + trial) % 2:
                    labels.reverse()
                for label in labels:
                    yield label, trial, question, case

    def _attempt(
        self, *, label: str, trial: int, question: str, case: BenchmarkCase
    ) -> dict[str, Any]:
        """
        Ask one agent one question and score the answer

        :param label: the agent label, either raw or metric
        :param trial: the zero-based repetition number
        :param question: the question text
        :param case: the scoring metadata for the question
        :returns: the evidence and outcome for this attempt
        """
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
            row.update(self._ask(agent_id=self.agents[label], question=question))
            row["status"] = self._score(response=row, expected=case.expected)
        except (DatabricksError, OperationFailed, TimeoutError) as exc:
            # Keep failed attempts in the denominator and continue the comparison
            row.update(status="error", error=str(exc))
        row["seconds"] = round(perf_counter() - start, 3)
        return row

    def _consistency(self, attempts: list[dict[str, Any]]) -> float | None:
        """
        Measure how often a numeric question returns one value on every repetition

        :param attempts: the attempts of one agent
        :returns: the share of consistent questions, or None for a single repetition
        """
        questions = {
            _result["question"]
            for _result in attempts
            if _result["category"] != "undefined"
        }
        if self.repetitions < 2 or not questions:
            return None
        consistent = 0
        for question in questions:
            values = [
                Decimal(str(_result["value"]))
                for _result in attempts
                if _result["question"] == question
                and _result["status"] in ("correct", "incorrect")
            ]
            consistent += len(values) == self.repetitions and len(set(values)) == 1
        return consistent / len(questions)

    def _summarize(self, attempts: list[dict[str, Any]]) -> AgentSummary:
        """
        Score all attempts made by one agent

        :param attempts: the attempts of one agent
        :returns: the aggregate scores
        """
        hits = [_result["status"] == "correct" for _result in attempts]
        numeric = [
            _result["status"] == "correct"
            for _result in attempts
            if _result["category"] != "undefined"
        ]
        times = [
            _result["seconds"] for _result in attempts if _result["status"] != "error"
        ]

        # Report category accuracy separately so simple counts cannot mask
        # a gap in business vocabulary or an unsupported numeric guess
        by_category: dict[str, dict[str, int | float]] = {}
        for category in sorted({_result["category"] for _result in attempts}):
            scores = [
                _result["status"] == "correct"
                for _result in attempts
                if _result["category"] == category
            ]
            by_category[category] = {
                "attempts": len(scores),
                "correct": sum(scores),
                "accuracy": mean(scores),
            }

        return {
            "value_accuracy": mean(numeric) if numeric else None,
            "mean_latency_seconds": round(mean(times), 3) if times else None,
            "consistency": self._consistency(attempts),
            "by_category": by_category,
            "attempts": len(attempts),
            "correct": sum(hits),
            "accuracy": mean(hits),
            "errors": sum(
                _result["status"] in ("error", "result_unavailable")
                for _result in attempts
            ),
        }

    def run(self, cases: dict[str, BenchmarkCase | Decimal]) -> EvaluationReport:
        """
        Compare both agents against the same local answer key

        :param cases: questions mapped to scoring metadata or legacy numeric values
        :returns: per-agent scores and the evidence for each attempt
        :raises ValueError: if the answer key is empty
        """
        if not cases:
            raise ValueError("Provide at least one benchmark question")

        results = [
            self._attempt(label=label, trial=trial, question=question, case=case)
            for label, trial, question, case in self._plan(cases)
        ]
        summary = {
            label: self._summarize(
                [_result for _result in results if _result["agent"] == label]
            )
            for label in self.agents
        }
        return {"agents": self.agents, "summary": summary, "results": results}
