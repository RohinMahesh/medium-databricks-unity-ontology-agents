import re
from dataclasses import dataclass, field

from databricks.sdk.errors import NotFound

from medium_databricks_unity_ontology_agents.model.semantic import SemanticSpec
from medium_databricks_unity_ontology_agents.utils.file_paths import TABLE_SPEC_MAPPING


@dataclass(kw_only=True)
class SampleDataSpec(SemanticSpec):
    """
    Copies sample tables into Unity Catalog

    :param table_mapping: source to destination names, both in catalog.schema.table form
    """

    table_mapping: dict[str, str] = field(
        default_factory=lambda: TABLE_SPEC_MAPPING.copy()
    )

    def __post_init__(self) -> None:
        if not isinstance(self.table_mapping, dict) or not self.table_mapping:
            raise ValueError("Provide at least one table mapping")

        # Validate both sides before interpolating any identifiers into SQL
        identifier = r"[A-Za-z_][A-Za-z0-9_]*"
        full_name = re.compile(rf"{identifier}\.{identifier}\.{identifier}")
        for source, destination in self.table_mapping.items():
            for role, name in (("source", source), ("destination", destination)):
                if not isinstance(name, str) or not full_name.fullmatch(name):
                    raise ValueError(
                        f"Expected catalog.schema.table for {role}: {name!r}"
                    )

        destinations = {name.lower() for name in self.table_mapping.values()}
        if len(destinations) != len(self.table_mapping):
            raise ValueError("Destination table names must be distinct")
        super().__post_init__()

    def find(self) -> bool:
        """
        Check whether the entire set of destination tables exists

        :returns: True only if every mapped destination exists
        """
        try:
            return all(
                self.ws_client.tables.exists(full_name=destination).table_exists
                for destination in self.table_mapping.values()
            )
        except NotFound:
            # A missing catalog or schema also means the set is incomplete
            return False

    def create(self) -> None:
        """
        Create the catalog and schema before copying the mapped tables
        """
        # Preserve mapping order and create each destination namespace only once
        schemas = dict.fromkeys(
            name.rsplit(".", 1)[0] for name in self.table_mapping.values()
        )
        catalogs = dict.fromkeys(schema.split(".")[0] for schema in schemas)
        for catalog in catalogs:
            self._execute_sql(statement=f"CREATE CATALOG IF NOT EXISTS {catalog}")
        for schema in schemas:
            self._execute_sql(statement=f"CREATE SCHEMA IF NOT EXISTS {schema}")

        # Retrying after a failed copy leaves previously created tables untouched.
        for source, destination in self.table_mapping.items():
            self._execute_sql(
                statement=f"CREATE TABLE IF NOT EXISTS {destination} "
                f"AS SELECT * FROM {source}"
            )
