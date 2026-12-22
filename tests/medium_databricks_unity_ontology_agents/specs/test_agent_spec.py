from unittest.mock import Mock, call
from uuid import UUID

import pytest
from databricks.sdk.common.types.fieldmask import FieldMask
from databricks.sdk.service.genieagents import GenieAgent

from medium_databricks_unity_ontology_agents.specs.agents import GenieAgentSpec
from medium_databricks_unity_ontology_agents.utils.constants import (
    GENIE_RAW_AGENT_DISPLAY_NAME,
)
from medium_databricks_unity_ontology_agents.utils.file_paths import (
    GENIE_RAW_AGENT_TABLES,
)
from medium_databricks_unity_ontology_agents.utils.prompts import (
    GENIE_RAW_AGENT_SYSTEM_PROMPT,
)


@pytest.fixture
def agent_args(ws_client):
    return {
        "display_name": GENIE_RAW_AGENT_DISPLAY_NAME,
        "tables": GENIE_RAW_AGENT_TABLES,
        "instructions": GENIE_RAW_AGENT_SYSTEM_PROMPT,
        "description": "Answers sales questions",
        "ws_client": ws_client,
    }


@pytest.fixture
def agent(agent_args):
    return GenieAgentSpec(**agent_args)


@pytest.mark.parametrize(
    "overrides,error",
    [
        ({}, None),
        ({"display_name": " "}, "cannot be empty"),
        ({"description": ""}, "cannot be empty"),
        ({"instructions": "\t"}, "cannot be empty"),
        ({"tables": []}, "at least one table"),
    ],
)
def test_post_init(agent_args, overrides, error):
    if error:
        with pytest.raises(ValueError, match=error):
            GenieAgentSpec(**(agent_args | overrides))
        return
    spec = GenieAgentSpec(**agent_args)
    assert spec.display_name == GENIE_RAW_AGENT_DISPLAY_NAME
    assert spec.tables == GENIE_RAW_AGENT_TABLES
    assert spec.instructions == GENIE_RAW_AGENT_SYSTEM_PROMPT
    assert spec.sample_questions == []
    assert spec.example_sql == []


@pytest.mark.parametrize(
    "samples,examples",
    [
        ([], []),
        (["Sales?", "Orders?"], []),
        ([], [("One?", "SELECT 1"), ("Two?", "SELECT 2")]),
        (["Sales?", "Orders?"], [("One?", "SELECT 1"), ("Two?", "SELECT 2")]),
    ],
)
def test_define_agent(agent_args, samples, examples):
    agent_args["tables"] = ["main.sales.orders", "main.sales.customers"]
    agent = GenieAgentSpec(**agent_args, sample_questions=samples, example_sql=examples)
    ids = [UUID(int=i) for i in range(len(samples) + len(examples) + 1, 0, -1)]
    agent._create_uuid = Mock(side_effect=ids)

    result = agent.define_agent()

    assert isinstance(result, GenieAgent)
    assert result.display_name == GENIE_RAW_AGENT_DISPLAY_NAME
    assert result.description == agent_args["description"]
    assert result.warehouse_id == "test-warehouse"
    definition = result.definition
    assert [table.identifier for table in definition.resources.tables] == sorted(
        agent_args["tables"]
    )
    instructions = definition.instructions
    assert instructions.text_instruction.id == ids[-1].hex
    assert instructions.text_instruction.content == GENIE_RAW_AGENT_SYSTEM_PROMPT
    if samples:
        assert [
            (q.id, q.question) for q in definition.config.sample_questions
        ] == sorted((uid.hex, q) for uid, q in zip(ids, samples))
    else:
        assert definition.config is None
    if examples:
        assert [
            (q.id, q.question, q.sql) for q in instructions.example_question_sqls
        ] == sorted(
            (uid.hex, q, sql) for uid, (q, sql) in zip(ids[len(samples) :], examples)
        )
    else:
        assert instructions.example_question_sqls is None


@pytest.mark.parametrize("matches", [True, False])
def test_find(agent, ws_client, matches):
    other = Mock(display_name=f"{GENIE_RAW_AGENT_DISPLAY_NAME} other")
    match = Mock(display_name=GENIE_RAW_AGENT_DISPLAY_NAME)
    listing = ws_client.genie_agents.list_genie_agents
    listing.return_value = [other, match] if matches else [other]

    assert agent.find() is (match if matches else None)
    listing.assert_called_once_with()


@pytest.mark.parametrize("exists", [True, False])
def test_create(agent, ws_client, exists):
    existing = Mock(spec=GenieAgent) if exists else None
    agent.find = Mock(return_value=existing)
    agent.define_agent = Mock()
    create = ws_client.genie_agents.create_genie_agent

    result = agent.create()

    if exists:
        assert result is existing
        create.assert_not_called()
        agent.define_agent.assert_not_called()
    else:
        assert result is create.return_value
        create.assert_called_once_with(genie_agent=agent.define_agent.return_value)


@pytest.mark.parametrize("exists", [True, False])
def test_update(agent, ws_client, exists):
    existing = Mock(spec=GenieAgent)
    existing.name = "agents/123"
    agent.find = Mock(return_value=existing if exists else None)
    agent.create = Mock()
    agent.define_agent = Mock()
    update = ws_client.genie_agents.update_genie_agent

    result = agent.update()

    if exists:
        assert result is update.return_value
        agent.create.assert_not_called()
        update.assert_called_once_with(
            name=existing.name,
            genie_agent=agent.define_agent.return_value,
            update_mask=FieldMask(field_mask=["description", "definition"]),
        )
    else:
        assert result is agent.create.return_value
        agent.create.assert_called_once_with()
        update.assert_not_called()


@pytest.mark.parametrize(
    "scenario, changes, error",
    [
        ("lookup", {}, None),
        ("created", {}, None),
        ("examples", {}, None),
        ("missing", {}, "Provision"),
        ("missing definition", {}, "Missing definition"),
        ("source", {"tables": ["other"]}, "Configuration mismatch"),
        ("instructions", {"instructions": "other"}, "Configuration mismatch"),
        ("warehouse", {"databricks_warehouse_id": "other"}, "Configuration mismatch"),
        ("description", {"description": "other"}, "Configuration mismatch"),
        (
            "changed SQL",
            {"example_sql": [("A?", "SELECT 3"), ("B?", "SELECT 2")]},
            "Configuration mismatch",
        ),
    ],
)
def test_get_verified_agent_id(agent, ws_client, monkeypatch, scenario, changes, error):
    if scenario in {"examples", "changed SQL"}:
        agent.sample_questions = ["A?", "B?"]
        agent.example_sql = [("A?", "SELECT 1"), ("B?", "SELECT 2")]

    # Capture the deployment before changing the local specification
    deployed = agent.define_agent()
    deployed.name = "agents/test-id"
    if scenario == "missing definition":
        deployed.definition = None
    for field, value in changes.items():
        monkeypatch.setattr(agent, field, value)

    api = ws_client.genie_agents
    api.list_genie_agents.return_value = [] if scenario == "missing" else [deployed]
    api.get_genie_agent.return_value = deployed
    supplied = deployed if scenario == "created" else None

    if error:
        with pytest.raises(ValueError, match=error) as exc:
            agent.get_verified_agent_id(agent=supplied)
        assert agent.display_name in str(exc.value)
    else:
        assert agent.get_verified_agent_id(agent=supplied) == "test-id"

    # Only read operations are allowed
    # A newly created agent skips the lookup
    expected_calls = [] if supplied else [call.list_genie_agents()]
    if scenario != "missing":
        expected_calls.append(call.get_genie_agent(name=deployed.name))
    assert api.method_calls == expected_calls
