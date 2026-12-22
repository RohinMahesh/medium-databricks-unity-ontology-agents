from medium_databricks_unity_ontology_agents.orchestration.agents import (
    DatabricksGenieAgents,
)
from medium_databricks_unity_ontology_agents.specs.agents import GenieAgentSpec
from medium_databricks_unity_ontology_agents.utils.constants import (
    GENIE_MCP_CONNECTION_NAME,
    GENIE_METRIC_AGENT_DESCRIPTION,
    GENIE_METRIC_AGENT_DISPLAY_NAME,
    GENIE_RAW_AGENT_DESCRIPTION,
    GENIE_RAW_AGENT_DISPLAY_NAME,
)
from medium_databricks_unity_ontology_agents.utils.file_paths import (
    GENIE_METRIC_AGENT_TABLES,
    GENIE_RAW_AGENT_TABLES,
)
from medium_databricks_unity_ontology_agents.utils.prompts import (
    GENIE_METRIC_AGENT_SYSTEM_PROMPT,
    GENIE_RAW_AGENT_SYSTEM_PROMPT,
)


def build_agent_specs() -> dict[str, GenieAgentSpec]:
    """
    Build the Bakehouse specifications shared by deployment

    :returns: agent specifications keyed by their role in the comparison
    :raises ValueError: if the sources or warehouse are misconfigured
    """
    # Reject the repository placeholders before constructing workspace clients
    if not GENIE_RAW_AGENT_TABLES or not GENIE_METRIC_AGENT_TABLES:
        raise ValueError("Provide at least one raw table and at least one metric view")

    # Define the sources
    _sources = GENIE_RAW_AGENT_TABLES + GENIE_METRIC_AGENT_TABLES

    if len({name.lower() for name in _sources}) != len(_sources) or any(
        len(name.split(".")) != 3 or not all(part.strip() for part in name.split("."))
        for name in _sources
    ):
        raise ValueError(
            "Configure distinct catalog.schema.name values for all Genie sources"
        )

    # Define the base agent not using ontology
    raw = GenieAgentSpec(
        display_name=GENIE_RAW_AGENT_DISPLAY_NAME,
        tables=GENIE_RAW_AGENT_TABLES.copy(),
        description=GENIE_RAW_AGENT_DESCRIPTION,
        instructions=GENIE_RAW_AGENT_SYSTEM_PROMPT,
    )
    if not raw.databricks_warehouse_id:
        raise ValueError("Set DATABRICKS_WAREHOUSE_ID")

    # Define agent using ontology with metric views
    metric = GenieAgentSpec(
        display_name=GENIE_METRIC_AGENT_DISPLAY_NAME,
        tables=GENIE_METRIC_AGENT_TABLES.copy(),
        mcp_connections=[GENIE_MCP_CONNECTION_NAME],
        description=GENIE_METRIC_AGENT_DESCRIPTION,
        instructions=GENIE_METRIC_AGENT_SYSTEM_PROMPT,
        ws_client=raw.ws_client,
    )
    return {"raw": raw, "metric": metric}


if __name__ == "__main__":
    specs = build_agent_specs()
    DatabricksGenieAgents(agents=list(specs.values())).create_assets()
