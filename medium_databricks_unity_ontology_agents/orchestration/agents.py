from dataclasses import dataclass

from medium_databricks_unity_ontology_agents.model.orchestrators import (
    OrchestratorAsset,
)
from medium_databricks_unity_ontology_agents.specs.agents import GenieAgentSpec


@dataclass(kw_only=True)
class DatabricksGenieAgents(OrchestratorAsset):
    """
    Provision the supplied Genie agents in order

    :param agents: one or more agent specifications
    """

    agents: list[GenieAgentSpec]

    def __post_init__(self) -> None:
        super().__post_init__()
        if not self.agents:
            raise ValueError("Provide a nonempty list of Genie Agents")

    def create_assets(self) -> None:
        """
        Create or update each agent, then log its verified conversation ID
        """
        for spec in self.agents:
            # create() returns an existing agent untouched, so only new agents use it
            agent = spec.update() if spec.validate() else spec.create()
            agent_id = spec.get_verified_agent_id(agent=agent)
            self.logger.info(
                f"Genie agent {spec.display_name} ready with ID {agent_id}"
            )
