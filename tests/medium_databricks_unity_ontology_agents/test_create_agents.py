import pytest

from medium_databricks_unity_ontology_agents.utils.prompts import (
    GENIE_METRIC_AGENT_SYSTEM_PROMPT,
    GENIE_RAW_AGENT_SYSTEM_PROMPT,
)
from run_scripts import create_agents as agents


@pytest.mark.parametrize(
    "metric", ["catalog.schema.metric", "catalog.schema.raw", "..."]
)
def test_build_agent_specs(monkeypatch, metric, ws_client, workspace_client):
    raw = ["catalog.schema.first", "catalog.schema.raw"]
    monkeypatch.setattr(agents, "GENIE_RAW_AGENT_TABLES", raw)
    monkeypatch.setattr(
        agents, "GENIE_METRIC_AGENT_TABLES", [metric, "catalog.schema.reviews"]
    )
    if metric in raw or metric == "...":
        with pytest.raises(ValueError, match="distinct"):
            agents.build_agent_specs()
        return
    specs = agents.build_agent_specs()
    a, b = specs["raw"], specs["metric"]
    assert ws_client.mock_calls == []
    workspace_client.assert_called_once()
    assert a.ws_client is b.ws_client is ws_client
    assert a.tables == raw
    assert b.tables == [metric, "catalog.schema.reviews"]
    assert a.display_name == agents.GENIE_RAW_AGENT_DISPLAY_NAME
    assert b.display_name == agents.GENIE_METRIC_AGENT_DISPLAY_NAME
    assert a.display_name != b.display_name
    assert (
        a.description
        == b.description
        == agents.GENIE_RAW_AGENT_DESCRIPTION
        == agents.GENIE_METRIC_AGENT_DESCRIPTION
    )
    assert (
        a.instructions
        == b.instructions
        == GENIE_RAW_AGENT_SYSTEM_PROMPT
        == GENIE_METRIC_AGENT_SYSTEM_PROMPT
    )
    assert a.example_sql == b.example_sql == []
    assert a.databricks_warehouse_id == b.databricks_warehouse_id
