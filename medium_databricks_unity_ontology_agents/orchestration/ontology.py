from dataclasses import dataclass

from databricks.sdk import WorkspaceClient

from medium_databricks_unity_ontology_agents.model.orchestrators import (
    OrchestratorAsset,
)
from medium_databricks_unity_ontology_agents.specs.domains import DomainSpec
from medium_databricks_unity_ontology_agents.specs.pages import PageSpec
from medium_databricks_unity_ontology_agents.specs.views import MetricViewSpec
from medium_databricks_unity_ontology_agents.utils.file_paths import ONTOLOGY_FILES


@dataclass(kw_only=True)
class DatabricksUnityOntology(OrchestratorAsset):
    """
    Provisions the configured Bakehouse ontology or a complete set of custom assets

    :param domains: the custom domains to provision
    :param pages: the custom glossary pages
    :param metric_views: the custom metric views
    :param ws_client: the optional workspace client for the default assets
    """

    domains: list[DomainSpec] | None = None
    pages: list[PageSpec] | None = None
    metric_views: list[MetricViewSpec] | None = None
    ws_client: WorkspaceClient | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.domains is None and self.pages is None and self.metric_views is None:
            self._load_default_assets()
        self.execution_list = self._create_execution_list()

    def _load_default_assets(self) -> None:
        """
        Builds the configured domains and their pages and views with one shared client
        """
        self.domains = []
        self.pages = []
        self.metric_views = []

        for domain_path, page_path, views in ONTOLOGY_FILES:
            domain = DomainSpec(path=domain_path, ws_client=self.ws_client)
            self.ws_client = domain.ws_client
            self.domains.append(domain)
            self.pages.append(PageSpec(path=page_path, domain=domain))
            for name, path in views.items():
                self.metric_views.append(
                    MetricViewSpec(full_name=name, path=path, domain=domain)
                )

    def _create_execution_list(self) -> list[DomainSpec | MetricViewSpec | PageSpec]:
        """
        Validates the asset lists and order them by dependency

        :returns: domains followed by metric views and glossary pages
        :raises ValueError: if any required asset list is missing or empty
        """
        if not self.domains or not self.pages or not self.metric_views:
            raise ValueError(
                "Ontology requires at least 1 Domain, Page, and Metric View!"
            )
        return [*self.domains, *self.metric_views, *self.pages]

    def create_assets(self) -> None:
        """
        Creates the required Domains, Metric Views, and Pages
        """
        for spec in self.execution_list:
            spec.create()
            self.logger.info("Asset ready: %s", type(spec).__name__)
