from abc import ABC, abstractmethod
from dataclasses import dataclass

from medium_databricks_unity_ontology_agents.utils.helpers import create_logger


@dataclass(kw_only=True)
class OrchestratorAsset(ABC):
    """
    Common interface for provisioning Databricks assets
    """

    def __post_init__(self) -> None:
        self.logger = create_logger(name=__name__)

    @abstractmethod
    def create_assets(self) -> None:
        """
        Creates the Databricks assets
        """
