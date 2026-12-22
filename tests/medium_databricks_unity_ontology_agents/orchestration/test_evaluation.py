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
    GenieEvaluation,
)
from medium_databricks_unity_ontology_agents.utils.constants import DATABRICKS_TIMEOUT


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
    "first,status,accuracy,consistent",
    [
        ({"value": "1.00"}, "correct", 1, 1),
        ({"value": "2"}, "incorrect", 0.5, 0),
        ({"value": None}, "non_numeric", 0.5, 0),
        ({"status": "no_query"}, "no_query", 0.5, 0),
        (OperationFailed("failed"), "error", 0.5, 0),
        (TimeoutError(), "error", 0.5, 0),
    ],
)
def test_run(ws_client, first, status, accuracy, consistent):
    evaluation = GenieEvaluation(
        ws_client=ws_client, raw_id="a", metric_id="b", repetitions=2
    )
    evaluation._ask = Mock(
        side_effect=[first, {"value": "2"}, {"value": "2"}, {"value": "1"}]
    )
    report = evaluation.run(cases={"question": Decimal(1)})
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
