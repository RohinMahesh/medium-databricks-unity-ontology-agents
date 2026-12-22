from dataclasses import dataclass, field

from medium_databricks_unity_ontology_agents.model.orchestrators import (
    OrchestratorAsset,
)
from medium_databricks_unity_ontology_agents.specs.tables import SampleDataSpec


@dataclass(kw_only=True)
class SampleDataCreation(OrchestratorAsset):
    """
    Creates sample data for ontology

    :param sample_data_spec: the sample data spec for table creation
    """

    sample_data_spec: SampleDataSpec = field(default_factory=SampleDataSpec)

    def create_assets(self) -> None:
        """
        Create the sample namespace and all mapped tables.
        """
        self.sample_data_spec.create()
