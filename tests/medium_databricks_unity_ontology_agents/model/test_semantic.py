import uuid
from unittest.mock import Mock

import pytest
from databricks.sdk.service.sql import ServiceError, StatementState, StatementStatus

from medium_databricks_unity_ontology_agents.model import semantic
from medium_databricks_unity_ontology_agents.utils.constants import DATABRICKS_TIMEOUT
from medium_databricks_unity_ontology_agents.utils.file_paths import TABLE_SPEC_CATALOG


class ConcreteSpec(semantic.SemanticSpec):
    find = Mock()
    create = Mock()


@pytest.mark.parametrize("injected", [True, False])
def test_post_init(workspace_client, injected):
    client = Mock() if injected else None
    spec = ConcreteSpec(ws_client=client)

    assert spec.logger.name == semantic.__name__
    assert spec.databricks_host == "https://workspace.invalid"
    assert spec.databricks_token == "test-token"
    assert spec.databricks_warehouse_id == "test-warehouse"
    if injected:
        assert spec.ws_client is client
        workspace_client.assert_not_called()
    else:
        assert spec.ws_client is workspace_client.return_value
        workspace_client.assert_called_once_with(
            host=spec.databricks_host, token=spec.databricks_token
        )


@pytest.mark.parametrize(
    "host, token", [("https://other.invalid", "other-token"), (None, None)]
)
def test_create_workspace_client(workspace_client, host, token):
    spec = ConcreteSpec(ws_client=Mock())
    spec.databricks_host = host
    spec.databricks_token = token

    assert spec._create_workspace_client() is workspace_client.return_value
    workspace_client.assert_called_once_with(host=host, token=token)


@pytest.mark.parametrize(
    "statement, state, message",
    [
        ("", None, None),
        (" \n", None, None),
        (
            f"CREATE CATALOG IF NOT EXISTS {TABLE_SPEC_CATALOG}",
            StatementState.SUCCEEDED,
            None,
        ),
        ("SELECT 3", StatementState.RUNNING, None),
        ("SELECT 4", StatementState.PENDING, None),
        ("SELECT 1", StatementState.FAILED, "invalid column"),
        ("SELECT 2", StatementState.CANCELED, None),
    ],
)
def test_execute_sql(ws_client, monkeypatch, statement, state, message):
    spec = ConcreteSpec(ws_client=ws_client)
    execute = ws_client.statement_execution.execute_statement
    if state is None:
        with pytest.raises(ValueError, match="valid SQL statement"):
            spec._execute_sql(statement)
        execute.assert_not_called()
        return

    execute.return_value.status = StatementStatus(
        state=state, error=ServiceError(message=message) if message else None
    )
    poll = ws_client.statement_execution.get_statement
    execute.return_value.statement_id = "test-id"
    monkeypatch.setattr(semantic, "sleep", Mock())
    if state == StatementState.PENDING:
        monkeypatch.setattr(
            semantic, "monotonic", Mock(side_effect=[0, DATABRICKS_TIMEOUT])
        )
        with pytest.raises(TimeoutError, match="test-id"):
            spec._execute_sql(statement)
        poll.assert_not_called()
    elif state == StatementState.RUNNING:
        poll.return_value.status = StatementStatus(state=StatementState.SUCCEEDED)
        assert spec._execute_sql(statement) is None
        poll.assert_called_once_with(statement_id="test-id")
    elif state == StatementState.SUCCEEDED:
        assert spec._execute_sql(statement) is None
    else:
        with pytest.raises(RuntimeError) as error:
            spec._execute_sql(statement)
        assert str(error.value) == f"Error executing SQL statement: {message or state}"

    execute.assert_called_once_with(
        warehouse_id="test-warehouse",
        statement=statement,
        wait_timeout=f"{min(DATABRICKS_TIMEOUT,50)}s",
    )


def test_create_uuid(ws_client):
    spec = ConcreteSpec(ws_client=ws_client)
    first = spec._create_uuid()
    assert isinstance(first, uuid.UUID)
    assert first.version == 4
    assert first != spec._create_uuid()


@pytest.mark.parametrize(
    "resource, expected",
    [(None, False), (False, False), (True, True), (object(), True)],
)
def test_validate(ws_client, resource, expected):
    spec = ConcreteSpec(ws_client=ws_client)
    spec.find = Mock(return_value=resource)

    assert spec.validate() is expected
    spec.find.assert_called_once_with()
