from unittest.mock import Mock, call

import pytest

from medium_databricks_unity_ontology_agents.orchestration.agents import (
    DatabricksGenieAgents,
)
from medium_databricks_unity_ontology_agents.specs.agents import GenieAgentSpec


@pytest.mark.parametrize("count", [None, 0, 1, 2])
def test_post_init(count):
    if count is None:
        with pytest.raises(TypeError, match="agents"):
            DatabricksGenieAgents()
        return
    agents = [Mock(spec=GenieAgentSpec) for _ in range(count)]
    if not agents:
        with pytest.raises(ValueError, match="list of Genie Agents"):
            DatabricksGenieAgents(agents=[])
        return
    assert DatabricksGenieAgents(agents=agents).agents == agents


@pytest.mark.parametrize("exists", [True, False])
@pytest.mark.parametrize("count", [1, 2, 3])
def test_create_assets(count, exists):
    calls = Mock()
    agents = [Mock(spec=GenieAgentSpec) for _ in range(count)]
    for index, agent in enumerate(agents):
        agent.display_name = f"agent_{index}"
        agent.validate.return_value = exists
        calls.attach_mock(agent, f"agent_{index}")

    DatabricksGenieAgents(agents=agents).create_assets()

    expected = []
    for index, agent in enumerate(agents):
        spec = getattr(call, f"agent_{index}")
        action = agent.update if exists else agent.create
        expected.extend(
            [
                spec.validate(),
                spec.update() if exists else spec.create(),
                spec.get_verified_agent_id(agent=action.return_value),
            ]
        )
    assert calls.mock_calls == expected
