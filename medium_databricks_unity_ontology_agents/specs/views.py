from dataclasses import dataclass, field
from pathlib import Path

from databricks.sdk.errors import NotFound
from databricks.sdk.service.catalog import TableInfo, TableType

from medium_databricks_unity_ontology_agents.model.semantic import SemanticSpec
from medium_databricks_unity_ontology_agents.specs.domains import DomainSpec
from medium_databricks_unity_ontology_agents.utils.helpers import load_asset_attributes


@dataclass(kw_only=True)
class MetricViewSpec(SemanticSpec):
    """
    A Databricks UC Metric View tagged to a domain

    :param full_name: the name in the form `catalog.schema.view`
    :param path: the metric view YAML file
    :param domain: the domain whose tag is applied to the view
    """

    full_name: str
    path: Path
    domain: DomainSpec
    definition: str = field(init=False)

    def __post_init__(self) -> None:
        """Loads the metric YAML and defaults to the owning domain's workspace client."""
        attributes = load_asset_attributes(path=self.path, metric_view=True)
        self.definition = attributes["definition"]
        if not self.definition.strip():
            raise ValueError(f"{self.path} requires a nonempty metric definition")
        if self.ws_client is None:
            self.ws_client = self.domain.ws_client
        super().__post_init__()

    def find(self) -> TableInfo | None:
        """
        Looks up the Metric View by its full name

        :returns: the Metric View object
        """
        try:
            table = self.ws_client.tables.get(full_name=self.full_name)
        except NotFound:
            return None
        return table if table.table_type == TableType.METRIC_VIEW else None

    def create(self) -> TableInfo:
        """
        Creates the Metric View, or replaces its definition if it exists

        :returns: the metadata of the Metric View
        """
        # Replace the definition on every run so YAML edits reach the workspace
        self._execute_sql(
            statement=(
                f"CREATE OR REPLACE VIEW {self.full_name}\n"
                "WITH METRICS LANGUAGE YAML AS $$\n"
                f"{self.definition}$$"
            )
        )
        # Replacing a view may drop its tags, so always reapply the domain
        self._execute_sql(
            statement=f"ALTER VIEW {self.full_name} SET TAGS ('{self.domain.tag_key}' = '')"
        )
        return self.find()
