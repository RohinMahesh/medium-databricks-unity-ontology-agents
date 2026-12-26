from dataclasses import dataclass, field

from databricks.sdk.common.types.fieldmask import FieldMask
from databricks.sdk.service.genieagents import (
    GenieAgent,
    GenieAgentConfig,
    GenieAgentDefinition,
    GenieAgentExampleQuestionSql,
    GenieAgentInstructions,
    GenieAgentMcpConnection,
    GenieAgentResources,
    GenieAgentSampleQuestion,
    GenieAgentTable,
    GenieAgentTextInstruction,
)

from medium_databricks_unity_ontology_agents.model.semantic import SemanticSpec


@dataclass(kw_only=True)
class GenieAgentSpec(SemanticSpec):
    """
    A Databricks Genie Agent

    :param display_name: the agent name
    :param tables: the full names (catalog.schema.table) it can query
    :param instructions: the system prompt for the agent
    :param description: the short summary shown with the agent
    :param sample_questions: the sample questions suggested to users
    :param example_sql: the few-shot examples as (question, SQL) pairs
    :param mcp_connections: the list of MCP connectors for agent
    """

    display_name: str
    tables: list[str]
    instructions: str
    description: str
    sample_questions: list[str] = field(default_factory=list)
    example_sql: list[tuple[str, str]] = field(default_factory=list)
    mcp_connections: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        super().__post_init__()

        if (
            self.display_name.strip() == ""
            or self.instructions.strip() == ""
            or self.description.strip() == ""
        ):
            raise ValueError(
                "Display name, instructions, and description cannot be empty whitespace!"
            )
        if self.tables == []:
            raise ValueError(
                "The Genie Agent needs at least one table to be linked to!"
            )

    def define_agent(self) -> GenieAgent:
        """
        Builds the SDK payload for provisioning and configuration checks

        :returns: the defined Genie Agent object
        """
        # Omit optional sections when the agent has no examples
        samples: list[GenieAgentSampleQuestion] | None = None
        examples: list[GenieAgentExampleQuestionSql] | None = None

        # The Genie API expects questions and examples in ascending ID order
        if self.sample_questions:
            samples = sorted(
                (
                    GenieAgentSampleQuestion(
                        id=self._create_uuid().hex, question=_question
                    )
                    for _question in self.sample_questions
                ),
                key=lambda item: item.id,
            )
        if self.example_sql:
            examples = sorted(
                (
                    GenieAgentExampleQuestionSql(
                        id=self._create_uuid().hex, question=_question, sql=_sql
                    )
                    for _question, _sql in self.example_sql
                ),
                key=lambda item: item.id,
            )

        return GenieAgent(
            display_name=self.display_name,
            description=self.description,
            warehouse_id=self.databricks_warehouse_id,
            definition=GenieAgentDefinition(
                config=GenieAgentConfig(sample_questions=samples) if samples else None,
                resources=GenieAgentResources(
                    tables=[
                        GenieAgentTable(identifier=_table)
                        for _table in sorted(self.tables)
                    ],
                    mcp_connections=(
                        [
                            GenieAgentMcpConnection(mcp_connection=name)
                            for name in sorted(self.mcp_connections)
                        ]
                        if self.mcp_connections and self.mcp_connections != []
                        else None
                    ),
                ),
                instructions=GenieAgentInstructions(
                    text_instruction=GenieAgentTextInstruction(
                        id=self._create_uuid().hex, content=self.instructions
                    ),
                    example_question_sqls=examples if examples else None,
                ),
            ),
        )

    def find(self) -> GenieAgent | None:
        """
        Looks up the agent by display name

        :returns: the matching Genie agent
        """
        # Display names may repeat across folders. Never pick an arbitrary match.
        matches = [
            agent
            for agent in self.ws_client.genie_agents.list_genie_agents()
            if agent.display_name == self.display_name
        ]
        if len(matches) > 1:
            raise ValueError(f"Ambiguous Genie agent name: {self.display_name}")
        return matches[0] if matches else None

    def get_verified_agent_id(self, *, agent: GenieAgent | None = None) -> str:
        """
        Verifies a deployed agent against its local specification

        :param agent: the result of provisioning, or omit to look up an existing agent
        :returns: the agent ID used by the conversation API
        :raises ValueError: if the deployment is missing or differs from the specification
        """
        if agent is None:
            agent = self.find()
        if not agent or not agent.name:
            raise ValueError(f"Provision {self.display_name} first")

        # Listing agents returns metadata. Fetch the full definition before comparing.
        deployed = self.ws_client.genie_agents.get_genie_agent(name=agent.name)
        if deployed.definition is None:
            raise ValueError(f"Missing definition for {self.display_name}")
        actual = deployed.definition.as_dict()
        expected = self.define_agent().definition.as_dict()
        for definition in (actual, expected):
            # Generated IDs change with each build and determine the API sort order.
            instructions = definition.get("instructions", {})
            instructions.get("text_instruction", {}).pop("id", None)
            config = definition.get("config", {})
            for items in (
                config.get("sample_questions", []),
                instructions.get("example_question_sqls", []),
            ):
                for item in items:
                    item.pop("id", None)
                items.sort(
                    key=lambda item: (item.get("question", ""), item.get("sql", ""))
                )
            if not config:
                definition.pop("config", None)

        if (
            actual != expected
            or deployed.warehouse_id != self.databricks_warehouse_id
            or deployed.description != self.description
        ):
            raise ValueError(
                f"Configuration mismatch for {self.display_name}. Check the sources, "
                "warehouse, description and instructions."
            )
        return agent.name.removeprefix("agents/")

    def create(self) -> GenieAgent:
        """
        Creates the Genie agent

        :returns: the created Genie agent
        """
        return self.find() or self.ws_client.genie_agents.create_genie_agent(
            genie_agent=self.define_agent()
        )

    def update(self) -> GenieAgent:
        """
        Overwrites an existing agent's description and definition

        :returns: the updated Genie agent
        """
        existing = self.find()
        if existing is None:
            self.logger.warning(
                f"Genie agent {self.display_name} not found, creating new one."
            )
            return self.create()

        return self.ws_client.genie_agents.update_genie_agent(
            name=existing.name,
            genie_agent=self.define_agent(),
            update_mask=FieldMask(field_mask=["description", "definition"]),
        )
