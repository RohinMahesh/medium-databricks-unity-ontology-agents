from decimal import Decimal
from unittest.mock import Mock, call, patch

import pytest
import requests
from databricks.sdk.errors import DatabricksError, OperationFailed

from medium_databricks_unity_ontology_agents.orchestration import evaluation as module
from medium_databricks_unity_ontology_agents.orchestration.evaluation import (
    BenchmarkCase,
    GenieEvaluation,
)
from medium_databricks_unity_ontology_agents.utils.constants import DATABRICKS_TIMEOUT


@pytest.fixture
def evaluation(ws_client):
    return GenieEvaluation(ws_client=ws_client, raw_id="a", metric_id="b")


@pytest.fixture
def benchmark_cases():
    return {
        "control": BenchmarkCase(
            case_id="C01", category="control", expected=Decimal(42)
        ),
        "undefined": BenchmarkCase(
            case_id="U01", category="undefined", expected="Please define X."
        ),
    }


@pytest.fixture
def empty_response():
    return {"answer": [], "sql": [], "tools": []}


@pytest.fixture
def output_items():
    sql = {
        "type": "function_call",
        "name": "execute_sql",
        "arguments": '{"sql":"SELECT 42"}',
    }
    return {
        "sql": sql,
        "empty_sql": {**sql, "arguments": "{}"},
        "search": {"type": "mcp_call", "name": "search"},
        "read": {"type": "mcp_call", "name": "read"},
        "other": {"type": "function_call", "name": "other"},
        "user": {"type": "message", "role": "user", "content": [{"text": "ignored"}]},
    }


@pytest.fixture
def event_streams(output_items):
    sql = output_items["sql"]
    search = output_items["search"]
    done = "response.output_item.done"
    return {
        "empty": [],
        "completed": [
            {"type": "response.output_item.added", "item": sql},
            {"type": done, "item": search},
            {"type": "response.output_text.delta"},
            {"type": done, "item": sql},
            {"type": "response.completed"},
        ],
        "failed": [{"type": done, "item": sql}, {"type": "response.failed"}],
        "interrupted": [{"type": done, "item": search}],
    }


@pytest.fixture
def attempts(request):
    correct = {
        "question": "Q",
        "category": "control",
        "status": "correct",
        "value": 42,
        "seconds": 1,
    }
    wrong = {**correct, "status": "incorrect", "value": 41, "seconds": 2}
    error = {"question": "Q", "category": "control", "status": "error", "seconds": 20}
    rows = {
        "correct": correct,
        "wrong": wrong,
        "error": error,
        "clarified": {
            "question": "X",
            "category": "undefined",
            "status": "correct",
            "seconds": 4,
        },
        "decimal": {**correct, "value": "42.00"},
        "wrong_y": {**wrong, "question": "Y"},
        "error_y": {**error, "question": "Y"},
        "null": {**wrong, "value": None},
        "text": {**wrong, "value": "unknown"},
        "infinite": {**wrong, "value": "Infinity"},
        "missing_value": {"question": "Q", "status": "incorrect", "answer": []},
    }
    return [rows[name].copy() for name in request.param]


def assistant(*blocks):
    return {"type": "message", "role": "assistant", "content": list(blocks)}


def table(rows, **metadata):
    return {"metadata": {"preview_rows": rows, **metadata}}


@pytest.mark.parametrize(
    "raw, metric, repetitions, error",
    [
        ("a", "b", 1, None),
        ("a", "b", 3, None),
        ("a", "a", 1, "Two distinct"),
        ("", "b", 1, "Two distinct"),
        ("a", "", 1, "Two distinct"),
        ("a", "b", 0, "positive"),
        ("a", "b", -1, "positive"),
    ],
)
def test_post_init(ws_client, raw, metric, repetitions, error):
    kwargs = {
        "ws_client": ws_client,
        "raw_id": raw,
        "metric_id": metric,
        "repetitions": repetitions,
    }
    if error:
        with pytest.raises(ValueError, match=error):
            GenieEvaluation(**kwargs)
    else:
        assert GenieEvaluation(**kwargs).repetitions == repetitions


@pytest.mark.parametrize(
    "statuses, expected",
    [
        ([], 0),
        (["incorrect", "error"], 0),
        (["correct", "incorrect", "correct", "error"], 2),
    ],
)
def test_count_correct(statuses, expected):
    assert GenieEvaluation._count_correct([{"status": s} for s in statuses]) == expected


@pytest.mark.parametrize(
    "category, response, status",
    [
        ("control", {"answer": ["42"], "value": 42}, "correct"),
        ("control", {"answer": ["41"], "value": 41}, "incorrect"),
        (
            "undefined",
            {"answer": ["Please define X."], "status": "no_query"},
            "correct",
        ),
        ("control", DatabricksError("API failure"), "error"),
        ("control", OperationFailed("failed"), "error"),
        ("control", TimeoutError("timeout"), "error"),
        ("control", requests.ConnectionError("offline"), "error"),
    ],
)
def test_evaluate_question(
    evaluation, benchmark_cases, empty_response, category, response, status
):
    case = benchmark_cases[category]
    if isinstance(response, dict):
        response = {**empty_response, **response}
    ask = Mock(side_effect=[response])
    evaluation._ask_agent = ask
    with patch.object(module, "perf_counter", side_effect=[10, 11.2346]):
        row = evaluation._evaluate_question("a", "How many?", case)
    ask.assert_called_once_with(agent_id="a", question="How many?")
    details = {"error": str(response)} if isinstance(response, Exception) else response
    assert row == {
        "question": "How many?",
        "case_id": case.case_id,
        "category": case.category,
        "expected": str(case.expected),
        **details,
        "status": status,
        "seconds": 1.235,
    }


@pytest.mark.parametrize(
    "stream, item_names, outcome",
    [
        ("empty", [], "no response"),
        ("completed", ["search", "sql"], "response.completed"),
        ("failed", ["sql"], "response.failed"),
        ("interrupted", ["search"], "response.output_item.done"),
    ],
)
def test_ask_agent(
    evaluation, event_streams, output_items, stream, item_names, outcome
):
    events = event_streams[stream]
    items = [output_items[name] for name in item_names]

    evaluation._send_question = Mock(return_value=events)
    evaluation._extract_response = Mock()
    result = evaluation._ask_agent("b", "Question")
    evaluation._send_question.assert_called_once_with(agent_id="b", question="Question")
    evaluation._extract_response.assert_called_once_with(items=items, outcome=outcome)
    assert result is evaluation._extract_response.return_value


@pytest.mark.parametrize(
    "lines, expected, http_error",
    [
        (
            [
                "",
                ": keepalive",
                "event: message",
                'data: {"type":"start"}',
                'data:{"text":"café"}',
                "data: [DONE] ",
                "data: invalid",
            ],
            [{"type": "start"}, {"text": "café"}],
            None,
        ),
        ([], [], None),
        (['data: {"type":"response.failed"}'], [{"type": "response.failed"}], None),
        ([], None, requests.HTTPError("403")),
    ],
)
def test_send_question(evaluation, lines, expected, http_error):
    config = evaluation.ws_client.config
    config.host = "https://workspace.invalid/"
    config.authenticate.return_value = {"Authorization": "Bearer test"}
    with patch.object(module.requests, "post") as post:
        response = post.return_value.__enter__.return_value
        response.raise_for_status.side_effect = http_error
        response.iter_lines.return_value = iter(lines)
        if http_error:
            with pytest.raises(requests.HTTPError, match="403"):
                evaluation._send_question("a", "Question")
            response.iter_lines.assert_not_called()
        else:
            assert evaluation._send_question("a", "Question") == expected
            assert response.encoding == "utf-8"
            response.iter_lines.assert_called_once_with(decode_unicode=True)
        response.raise_for_status.assert_called_once_with()
        post.return_value.__exit__.assert_called_once()
        post.assert_called_once_with(
            "https://workspace.invalid/api/2.0/genie/agents/a/responses",
            headers={"Authorization": "Bearer test", "Accept": "text/event-stream"},
            json={
                "input": [
                    {
                        "type": "message",
                        "role": "user",
                        "content": [{"type": "input_text", "text": "Question"}],
                    }
                ]
            },
            stream=True,
            timeout=(10, DATABRICKS_TIMEOUT),
        )


@pytest.mark.parametrize(
    "items, outcome, expected",
    [
        (
            [
                "search",
                "read",
                "sql",
                assistant(
                    {"text": "Total", "metadata": None},
                    {"text": "42"},
                    table([[42]], total_row_count=1),
                ),
            ],
            "response.completed",
            {
                "answer": ["Total", "42"],
                "tools": ["search", "read"],
                "sql": ["SELECT 42"],
                "value": 42,
            },
        ),
        ([assistant(table([["42"]]))], "response.completed", {"value": "42"}),
        (
            ["search", "sql", assistant({"text": "partial"}, table([[42]]))],
            "response.failed",
            {
                "tools": ["search"],
                "sql": ["SELECT 42"],
                "answer": ["partial"],
                "status": "error",
                "error": "response.failed",
            },
        ),
        (
            [
                "other",
                "user",
                assistant({"text": "Please define X."}),
            ],
            "response.completed",
            {"answer": ["Please define X."], "status": "no_query"},
        ),
        (
            ["sql", "empty_sql"],
            "response.completed",
            {"sql": ["SELECT 42", ""], "status": "no_result"},
        ),
        (
            [assistant(table([[1]]), table([[2]]))],
            "response.completed",
            {"status": "multiple_results"},
        ),
        ([assistant(table([]))], "response.completed", {"status": "non_scalar"}),
        (
            [assistant(table([[1], [2]]))],
            "response.completed",
            {"status": "non_scalar"},
        ),
        ([assistant(table([[1, 2]]))], "response.completed", {"status": "non_scalar"}),
        (
            [assistant(table([[1]], total_row_count=2))],
            "response.completed",
            {"status": "non_scalar"},
        ),
    ],
)
def test_extract_response(output_items, empty_response, items, outcome, expected):
    items = [output_items[item] if isinstance(item, str) else item for item in items]
    assert GenieEvaluation._extract_response(items, outcome) == {
        **empty_response,
        **expected,
    }


@pytest.mark.parametrize(
    "response, expected, grade",
    [
        (
            {"answer": ["Total", "1,234.50 (https://source)"]},
            Decimal("1234.50"),
            "correct",
        ),
        ({"answer": ["See (https://source/42)"]}, Decimal(42), "incorrect"),
        ({"answer": ["41"], "value": 42}, Decimal(42), "incorrect"),
        ({"answer": []}, Decimal(0), "incorrect"),
        ({"answer": ["Please define X."]}, "Define X", "correct"),
        (
            {"answer": ["Please define X."], "sql": ["SELECT 42"]},
            "Define X",
            "incorrect",
        ),
        ({"answer": ["Can you clarify?"]}, "Define X", "incorrect"),
    ],
)
def test_grade_response(empty_response, response, expected, grade):
    assert (
        GenieEvaluation._grade_response({**empty_response, **response}, expected)
        == grade
    )


@pytest.mark.parametrize(
    "attempts, expected",
    [
        (
            ["correct", "wrong", "error", "clarified"],
            {
                "attempts": 4,
                "correct": 2,
                "accuracy": 0.5,
                "value_accuracy": 1 / 3,
                "mean_latency_seconds": 2.333,
                "errors": 1,
                "consistency": 0.0,
                "by_category": {
                    "control": {"attempts": 3, "correct": 1, "accuracy": 1 / 3},
                    "undefined": {"attempts": 1, "correct": 1, "accuracy": 1.0},
                },
            },
        ),
        (
            ["clarified", "clarified"],
            {
                "attempts": 2,
                "correct": 2,
                "accuracy": 1.0,
                "value_accuracy": None,
                "mean_latency_seconds": 4,
                "errors": 0,
                "consistency": None,
                "by_category": {
                    "undefined": {"attempts": 2, "correct": 2, "accuracy": 1.0}
                },
            },
        ),
        (
            ["error", "error"],
            {
                "attempts": 2,
                "correct": 0,
                "accuracy": 0.0,
                "value_accuracy": 0.0,
                "mean_latency_seconds": None,
                "errors": 2,
                "consistency": 0.0,
                "by_category": {
                    "control": {"attempts": 2, "correct": 0, "accuracy": 0.0}
                },
            },
        ),
    ],
    indirect=["attempts"],
)
def test_summarize_agent(evaluation, attempts, expected):
    evaluation.repetitions = 2
    assert evaluation._summarize_agent(attempts) == expected


@pytest.mark.parametrize(
    "repetitions, attempts, expected",
    [
        (1, ["correct"], None),
        (2, [], None),
        (2, ["correct", "decimal"], 1.0),
        (2, ["wrong", "wrong"], 1.0),
        (2, ["wrong", "correct"], 0.0),
        (3, ["correct", "correct"], 0.0),
        (2, ["correct", "error"], 0.0),
        (2, ["correct", "wrong_y", "correct", "error_y"], 0.5),
        (2, ["correct", "missing_value"], 0.0),
        (2, ["null", "null"], 0.0),
        (2, ["text", "text"], 0.0),
        (2, ["infinite", "infinite"], 0.0),
    ],
    indirect=["attempts"],
)
def test_measure_consistency(evaluation, repetitions, attempts, expected):
    evaluation.repetitions = repetitions
    assert evaluation._measure_consistency(attempts) == expected


@pytest.mark.parametrize(
    "questions, repetitions, order",
    [
        ([], 1, []),
        (["Q"], 1, [("Q", 1, "raw"), ("Q", 1, "metric")]),
        (
            ["X", "Q"],
            2,
            [
                ("X", 1, "raw"),
                ("X", 1, "metric"),
                ("X", 2, "metric"),
                ("X", 2, "raw"),
                ("Q", 1, "metric"),
                ("Q", 1, "raw"),
                ("Q", 2, "raw"),
                ("Q", 2, "metric"),
            ],
        ),
    ],
)
def test_run(evaluation, benchmark_cases, questions, repetitions, order):
    answers = {
        "X": benchmark_cases["undefined"],
        "Q": benchmark_cases["control"].expected,
    }
    cases = {question: answers[question] for question in questions}
    evaluation.repetitions = repetitions
    evaluation._evaluate_question = Mock(
        side_effect=lambda agent_id, question, case: {
            "question": question,
            "case_id": case.case_id,
        }
    )
    evaluation._summarize_agent = Mock(
        side_effect=[{"accuracy": 1.0}, {"accuracy": 0.5}]
    )
    if not cases:
        with pytest.raises(ValueError, match="at least one benchmark question"):
            evaluation.run(cases)
        evaluation._evaluate_question.assert_not_called()
        evaluation._summarize_agent.assert_not_called()
        return

    report = evaluation.run(cases)
    agents = {"raw": "a", "metric": "b"}
    normalized = {
        "X": benchmark_cases["undefined"],
        "Q": BenchmarkCase(
            case_id=str(len(cases)), category="numeric", expected=Decimal(42)
        ),
    }
    assert evaluation._evaluate_question.call_args_list == [
        call(agent_id=agents[label], question=question, case=normalized[question])
        for question, _, label in order
    ]
    results = [
        {
            "agent": label,
            "trial": trial,
            "question": question,
            "case_id": normalized[question].case_id,
        }
        for question, trial, label in order
    ]
    assert evaluation._summarize_agent.call_args_list == [
        call([row for row in results if row["agent"] == label]) for label in agents
    ]
    assert report == {
        "agents": agents,
        "results": results,
        "summary": {"raw": {"accuracy": 1.0}, "metric": {"accuracy": 0.5}},
    }
