from datetime import timedelta
from decimal import Decimal
from unittest.mock import Mock, call

import pytest
from databricks.sdk.errors import OperationFailed
from databricks.sdk.service.dashboards import (
    GenieAttachment,
    GenieMessage,
    GenieQueryAttachment,
    TextAttachment,
)
from databricks.sdk.service.sql import ResultData, ResultManifest, StatementResponse

from medium_databricks_unity_ontology_agents.orchestration.evaluation import (
    BenchmarkCase,
    GenieEvaluation,
)
from medium_databricks_unity_ontology_agents.utils.constants import DATABRICKS_TIMEOUT


@pytest.fixture
def evaluation(ws_client):
    return GenieEvaluation(ws_client=ws_client, raw_id="a", metric_id="b")


@pytest.fixture
def case():
    return BenchmarkCase(case_id="C01", category="control", expected=Decimal(1))


@pytest.mark.parametrize(
    "raw,metric,repetitions,valid",
    [
        ("a", "b", 1, True),
        ("a", "a", 1, False),
        ("", "b", 1, False),
        ("a", "b", 0, False),
    ],
)
def test_post_init(ws_client, raw, metric, repetitions, valid):
    if not valid:
        with pytest.raises(ValueError):
            GenieEvaluation(
                ws_client=ws_client,
                raw_id=raw,
                metric_id=metric,
                repetitions=repetitions,
            )
        return
    assert (
        GenieEvaluation(ws_client=ws_client, raw_id=raw, metric_id=metric).repetitions
        == repetitions
    )


@pytest.mark.parametrize(
    "count,rows,truncated,status",
    [
        (0, None, False, "no_query"),
        (2, None, False, "multiple_queries"),
        (1, None, False, "result_unavailable"),
        (1, [], False, "non_scalar"),
        (1, [["1", "2"]], False, "non_scalar"),
        (1, [["1"]], True, "non_scalar"),
        (1, [["1"]], False, None),
    ],
)
def test_ask(ws_client, count, rows, truncated, status):
    evaluation = GenieEvaluation(ws_client=ws_client, raw_id="a", metric_id="b")
    genie = ws_client.genie
    query = GenieAttachment(
        attachment_id="q", query=GenieQueryAttachment(query="SELECT 1")
    )
    genie.start_conversation_and_wait.return_value = GenieMessage(
        space_id="a",
        conversation_id="c",
        message_id="m",
        content="question",
        attachments=[GenieAttachment(text=TextAttachment(content="answer"))]
        + [query] * count,
    )
    fetch = genie.get_message_attachment_query_result
    fetch.return_value.statement_response = StatementResponse(
        manifest=ResultManifest(truncated=truncated),
        result=ResultData(data_array=rows) if rows is not None else None,
    )
    result = evaluation._ask(agent_id="a", question="question")
    genie.start_conversation_and_wait.assert_called_once_with(
        space_id="a", content="question", timeout=timedelta(seconds=DATABRICKS_TIMEOUT)
    )
    assert result["sql"] == ["SELECT 1"] * count
    assert result["answer"] == ["answer"]
    assert result.get("status") == status
    if status is None:
        assert result["value"] == "1"
    if count == 1:
        fetch.assert_called_once_with(
            space_id="a", conversation_id="c", message_id="m", attachment_id="q"
        )
    else:
        fetch.assert_not_called()


@pytest.mark.parametrize(
    "cases,first,status,accuracy,consistent",
    [
        ({"question": Decimal(1)}, {"value": "1.00"}, "correct", 1, 1),
        ({"question": Decimal(1)}, {"value": "2"}, "incorrect", 0.5, 0),
        ({"question": Decimal(1)}, {"value": None}, "non_numeric", 0.5, 0),
        ({"question": Decimal(1)}, {"status": "no_query"}, "no_query", 0.5, 0),
        ({"question": Decimal(1)}, OperationFailed("failed"), "error", 0.5, 0),
        ({"question": Decimal(1)}, TimeoutError(), "error", 0.5, 0),
        ({}, None, None, None, None),
    ],
)
def test_run(ws_client, cases, first, status, accuracy, consistent):
    evaluation = GenieEvaluation(
        ws_client=ws_client, raw_id="a", metric_id="b", repetitions=2
    )
    evaluation._ask = Mock(
        side_effect=[first, {"value": "2"}, {"value": "2"}, {"value": "1"}]
    )
    if not cases:
        with pytest.raises(ValueError, match="at least one"):
            evaluation.run(cases=cases)
        evaluation._ask.assert_not_called()
        return

    report = evaluation.run(cases=cases)

    assert evaluation._ask.call_args_list == [
        call(agent_id=agent, question="question") for agent in "abba"
    ]
    assert report["results"][0]["status"] == status
    assert report["summary"]["raw"]["accuracy"] == accuracy
    assert report["summary"]["raw"]["by_category"]["numeric"]["accuracy"] == accuracy
    assert report["summary"]["raw"]["consistency"] == consistent
    assert report["summary"]["metric"]["accuracy"] == 0
    assert report["summary"]["metric"]["consistency"] == 1


@pytest.mark.parametrize(
    "response, expected, outcome",
    [
        ({"value": "3.00"}, Decimal(3), "correct"),
        ({"value": "Infinity"}, Decimal(3), "non_numeric"),
        ({"value": "3"}, "Please define Velvet Circle?", "incorrect"),
        (
            {"status": "no_query", "answer": ["Please define Velvet Circle?"]},
            "Please define Velvet Circle?",
            "correct",
        ),
        (
            {"status": "no_query", "answer": ["Please define another term?"]},
            "Please define Velvet Circle?",
            "no_query",
        ),
        (
            {"status": "no_query", "answer": []},
            "Please define Velvet Circle?",
            "no_query",
        ),
        (
            {
                "status": "no_query",
                "answer": ["Please define Velvet Circle?"],
                "sql": ["SELECT 1"],
            },
            "Please define Velvet Circle?",
            "no_query",
        ),
    ],
)
def test_score(ws_client, response, expected, outcome):
    evaluation = GenieEvaluation(ws_client=ws_client, raw_id="a", metric_id="b")
    assert evaluation._score(response=response, expected=expected) == outcome


def test_agents(evaluation):
    assert evaluation.agents == {"raw": "a", "metric": "b"}


@pytest.mark.parametrize(
    "repetitions, cases, expected",
    [
        (
            1,
            {"first": Decimal(5)},
            [
                ("raw", 0, "first", "1", "numeric"),
                ("metric", 0, "first", "1", "numeric"),
            ],
        ),
        (
            2,
            {"first": Decimal(5), "second": Decimal(6)},
            [
                ("raw", 0, "first", "1", "numeric"),
                ("metric", 0, "first", "1", "numeric"),
                ("metric", 1, "first", "1", "numeric"),
                ("raw", 1, "first", "1", "numeric"),
                ("metric", 0, "second", "2", "numeric"),
                ("raw", 0, "second", "2", "numeric"),
                ("raw", 1, "second", "2", "numeric"),
                ("metric", 1, "second", "2", "numeric"),
            ],
        ),
        (
            1,
            {
                "first": BenchmarkCase(
                    case_id="C01", category="control", expected=Decimal(1)
                )
            },
            [
                ("raw", 0, "first", "C01", "control"),
                ("metric", 0, "first", "C01", "control"),
            ],
        ),
    ],
)
def test_plan(evaluation, repetitions, cases, expected):
    evaluation.repetitions = repetitions

    plan = list(evaluation._plan(cases))

    assert [
        (label, trial, question, item.case_id, item.category)
        for label, trial, question, item in plan
    ] == expected


@pytest.mark.parametrize(
    "outcome, status",
    [
        ({"value": "1"}, "correct"),
        ({"value": "2"}, "incorrect"),
        (OperationFailed("failed"), "error"),
        (TimeoutError(), "error"),
    ],
)
def test_attempt(evaluation, case, outcome, status):
    evaluation._ask = Mock(side_effect=[outcome])

    row = evaluation._attempt(label="metric", trial=1, question="q", case=case)

    evaluation._ask.assert_called_once_with(agent_id="b", question="q")
    assert row["agent"] == "metric"
    assert row["trial"] == 2
    assert row["case_id"] == "C01"
    assert row["category"] == "control"
    assert row["expected"] == "1"
    assert row["status"] == status
    assert row["seconds"] >= 0
    assert ("error" in row) == (status == "error")


@pytest.mark.parametrize(
    "repetitions, attempts, expected",
    [
        (
            1,
            [
                {
                    "question": "q",
                    "category": "numeric",
                    "status": "correct",
                    "value": "1",
                }
            ],
            None,
        ),
        (
            2,
            [
                {
                    "question": "q",
                    "category": "undefined",
                    "status": "correct",
                    "value": "1",
                }
            ]
            * 2,
            None,
        ),
        (
            2,
            [
                {
                    "question": "q",
                    "category": "numeric",
                    "status": "correct",
                    "value": "1",
                }
            ]
            * 2,
            1,
        ),
        (
            2,
            [
                {
                    "question": "q",
                    "category": "numeric",
                    "status": "correct",
                    "value": "1",
                },
                {
                    "question": "q",
                    "category": "numeric",
                    "status": "incorrect",
                    "value": "2",
                },
            ],
            0,
        ),
        (
            2,
            [
                {
                    "question": "q",
                    "category": "numeric",
                    "status": "correct",
                    "value": "1",
                },
                {"question": "q", "category": "numeric", "status": "error"},
            ],
            0,
        ),
        (
            2,
            [
                {
                    "question": "a",
                    "category": "numeric",
                    "status": "correct",
                    "value": "1",
                },
                {
                    "question": "a",
                    "category": "numeric",
                    "status": "correct",
                    "value": "1",
                },
                {
                    "question": "b",
                    "category": "numeric",
                    "status": "correct",
                    "value": "1",
                },
                {
                    "question": "b",
                    "category": "numeric",
                    "status": "incorrect",
                    "value": "2",
                },
            ],
            0.5,
        ),
    ],
)
def test_consistency(evaluation, repetitions, attempts, expected):
    evaluation.repetitions = repetitions
    assert evaluation._consistency(attempts) == expected


@pytest.mark.parametrize(
    "attempts, expected",
    [
        (
            [
                {
                    "question": "a",
                    "category": "control",
                    "status": "correct",
                    "seconds": 2,
                },
                {
                    "question": "b",
                    "category": "control",
                    "status": "incorrect",
                    "seconds": 4,
                },
                {
                    "question": "c",
                    "category": "undefined",
                    "status": "correct",
                    "seconds": 6,
                },
                {
                    "question": "d",
                    "category": "undefined",
                    "status": "error",
                    "seconds": 100,
                },
                {
                    "question": "e",
                    "category": "control",
                    "status": "result_unavailable",
                    "seconds": 8,
                },
            ],
            {
                "attempts": 5,
                "correct": 2,
                "accuracy": 0.4,
                "value_accuracy": pytest.approx(1 / 3),
                "mean_latency_seconds": 5,
                "errors": 2,
                "consistency": None,
                "by_category": {
                    "control": {
                        "attempts": 3,
                        "correct": 1,
                        "accuracy": pytest.approx(1 / 3),
                    },
                    "undefined": {"attempts": 2, "correct": 1, "accuracy": 0.5},
                },
            },
        ),
        (
            [
                {
                    "question": "a",
                    "category": "undefined",
                    "status": "error",
                    "seconds": 1,
                }
            ],
            {
                "attempts": 1,
                "correct": 0,
                "accuracy": 0,
                "value_accuracy": None,
                "mean_latency_seconds": None,
                "errors": 1,
            },
        ),
    ],
)
def test_summarize(evaluation, attempts, expected):
    summary = evaluation._summarize(attempts)

    for key, value in expected.items():
        assert summary[key] == value
