import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from statistics import mean
from time import perf_counter
from typing import Any, TypedDict

import requests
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
    Compares two agents in Agent mode using independent conversations

    :param ws_client: the workspace client used for both agents
    :param raw_id: the Genie agent ID for the raw tables
    :param metric_id: the Genie agent ID for the ontology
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

    @staticmethod
    def _count_correct(rows: list[dict[str, Any]]) -> int:
        """
        Counts the attempts graded as correct

        :param rows: the attempts to count
        :returns: the number of correct attempts
        """
        return sum(r["status"] == "correct" for r in rows)

    def _evaluate_question(
        self, agent_id: str, question: str, case: BenchmarkCase
    ) -> dict[str, Any]:
        """
        Asks one question and grades it

        :param agent_id: the Genie agent ID
        :param question: the question text
        :param case: the scoring metadata for the question
        :returns: the question, response, grade and latency
        """
        row: dict[str, Any] = {
            "question": question,
            "case_id": case.case_id,
            "category": case.category,
            "expected": str(case.expected),
        }
        start = perf_counter()
        try:
            row.update(self._ask_agent(agent_id=agent_id, question=question))
            row["status"] = self._grade_response(response=row, expected=case.expected)
        except (
            DatabricksError,
            OperationFailed,
            TimeoutError,
            requests.RequestException,
        ) as exc:
            # Record the failure as a miss and let the benchmark continue
            row.update(status="error", error=str(exc))
        row["seconds"] = round(perf_counter() - start, 3)
        return row

    def _ask_agent(self, agent_id: str, question: str) -> dict[str, Any]:
        """
        Asks one question in Agent mode

        :param agent_id: the Genie agent ID
        :param question: the question text without the expected answer
        :returns: the answer, SQL and tool calls with a value or a status
        """
        events = self._send_question(agent_id=agent_id, question=question)

        # Each finished step arrives as an item, such as a tool call or the answer
        items = [
            event["item"]
            for event in events
            if event["type"] == "response.output_item.done"
        ]
        # The last event reports whether the response completed
        outcome = events[-1]["type"] if events else "no response"
        return self._extract_response(items=items, outcome=outcome)

    def _send_question(self, agent_id: str, question: str) -> list[dict[str, Any]]:
        """
        Sends a question to the Agent mode API and collect the streamed events

        :param agent_id: the Genie agent ID
        :param question: the question text
        :returns: the events in the order they arrived
        """
        config = self.ws_client.config
        message = {
            "type": "message",
            "role": "user",
            "content": [{"type": "input_text", "text": question}],
        }
        events: list[dict[str, Any]] = []

        # Omitting the conversation ID starts a fresh conversation
        with requests.post(
            f"{config.host.rstrip('/')}/api/2.0/genie/agents/{agent_id}/responses",
            headers={**config.authenticate(), "Accept": "text/event-stream"},
            json={"input": [message]},
            stream=True,
            timeout=(10, DATABRICKS_TIMEOUT),
        ) as response:
            response.raise_for_status()
            response.encoding = "utf-8"
            for line in response.iter_lines(decode_unicode=True):
                # Event data is prefixed with "data:" and other lines can be skipped
                if not line or not line.startswith("data:"):
                    continue
                data = line.removeprefix("data:").strip()
                if data == "[DONE]":
                    break
                events.append(json.loads(data))
        return events

    @staticmethod
    def _extract_response(items: list[dict[str, Any]], outcome: str) -> dict[str, Any]:
        """
        Extracts the answer, SQL, tool calls and final value from the output items

        :param items: finished output items in order
        :param outcome: the type of the last event
        :returns: response details with either a single value or a status
        """
        answer: list[str] = []
        tables: list[dict[str, Any]] = []
        sql: list[str] = []
        tools: list[str] = []

        for item in items:
            kind = item.get("type")
            if kind == "mcp_call":
                # Ontology searches and page lookups appear here
                tools.append(item["name"])
            elif kind == "function_call" and item.get("name") == "execute_sql":
                sql.append(json.loads(item["arguments"]).get("sql", ""))
            elif kind == "message" and item.get("role") == "assistant":
                for block in item.get("content", []):
                    if block.get("text"):
                        answer.append(block["text"])
                    # Result tables carry their rows in the block metadata
                    metadata = block.get("metadata") or {}
                    if "preview_rows" in metadata:
                        tables.append(metadata)

        response = {"answer": answer, "sql": sql, "tools": tools}

        if outcome != "response.completed":
            return {**response, "status": "error", "error": outcome}
        if not tables:
            return {**response, "status": "no_result" if sql else "no_query"}
        if len(tables) > 1:
            return {**response, "status": "multiple_results"}

        # A numeric answer must be a single row with a single column
        rows = tables[0]["preview_rows"]
        is_single_cell = len(rows) == 1 and len(rows[0]) == 1
        if not is_single_cell or tables[0].get("total_row_count") not in (None, 1):
            return {**response, "status": "non_scalar"}
        return {**response, "value": rows[0][0]}

    @staticmethod
    def _grade_response(response: dict[str, Any], expected: Decimal | str) -> str:
        """
        Checks whether the agent gave the expected answer

        :param response: the extracted response
        :param expected: a number, or text for an undefined term
        :returns: 'correct' or 'incorrect'
        """
        # Ignore commas and anything after the first link
        answer = " ".join(response["answer"]).replace(",", "").split("(https://")[0]

        if isinstance(expected, str):
            # Undefined terms have no value, so the agent should ask and run no SQL
            is_correct = "define" in answer and not response["sql"]
        else:
            # Defined terms have one exact value that must appear in the answer
            is_correct = str(expected) in answer

        return "correct" if is_correct else "incorrect"

    def _summarize_agent(self, attempts: list[dict[str, Any]]) -> AgentSummary:
        """
        Aggregates the grades for one agent

        :param attempts: every attempt made by the agent
        :returns: overall and per-category scores
        """
        numeric = [r for r in attempts if r["category"] != "undefined"]
        times = [r["seconds"] for r in attempts if r["status"] != "error"]

        # Score each category separately so easy questions cannot hide a gap
        by_category = {}
        for category in sorted({r["category"] for r in attempts}):
            rows = [r for r in attempts if r["category"] == category]
            by_category[category] = {
                "attempts": len(rows),
                "correct": self._count_correct(rows),
                "accuracy": self._count_correct(rows) / len(rows),
            }

        return {
            "attempts": len(attempts),
            "correct": self._count_correct(attempts),
            "accuracy": self._count_correct(attempts) / len(attempts),
            "value_accuracy": (
                self._count_correct(numeric) / len(numeric) if numeric else None
            ),
            "mean_latency_seconds": round(mean(times), 3) if times else None,
            "consistency": self._measure_consistency(numeric),
            "errors": sum(r["status"] == "error" for r in attempts),
            "by_category": by_category,
        }

    def _measure_consistency(self, numeric: list[dict[str, Any]]) -> float | None:
        """
        Measures how often repeated trials return the same number

        :param numeric: attempts at questions with a numeric answer
        :returns: share of questions with identical values, or None for one trial
        """
        if self.repetitions == 1 or not numeric:
            return None

        # Group the returned values by question, right or wrong
        values: dict[str, list[Decimal]] = {r["question"]: [] for r in numeric}
        for r in numeric:
            if r["status"] not in ("correct", "incorrect") or r.get("value") is None:
                continue
            try:
                value = Decimal(str(r["value"]))
            except InvalidOperation:
                continue
            if value.is_finite():
                values[r["question"]].append(value)

        # A question is consistent if every trial returned the same value
        consistent = sum(
            len(found) == self.repetitions and len(set(found)) == 1
            for found in values.values()
        )
        return consistent / len(values)

    def run(self, cases: dict[str, BenchmarkCase | Decimal]) -> EvaluationReport:
        """
        Compares both agents against the same local answer key

        :param cases: questions mapped to scoring metadata or plain numeric answers
        :returns: per-agent scores and the evidence for each attempt
        :raises ValueError: if the answer key is empty
        """
        if not cases:
            raise ValueError("Provide at least one benchmark question")

        agents = {"raw": self.raw_id, "metric": self.metric_id}
        results: list[dict[str, Any]] = []

        for index, (question, case) in enumerate(cases.items()):
            # Wrap plain numeric answers so every case has the same shape
            if not isinstance(case, BenchmarkCase):
                case = BenchmarkCase(
                    case_id=str(index + 1), category="numeric", expected=case
                )
            for trial in range(self.repetitions):
                # Alternate which agent goes first to balance timing effects
                order = list(agents)
                if (index + trial) % 2:
                    order.reverse()
                for label in order:
                    result = self._evaluate_question(
                        agent_id=agents[label], question=question, case=case
                    )
                    results.append({"agent": label, "trial": trial + 1, **result})

        summary = {
            label: self._summarize_agent([r for r in results if r["agent"] == label])
            for label in agents
        }
        return {"agents": agents, "summary": summary, "results": results}
