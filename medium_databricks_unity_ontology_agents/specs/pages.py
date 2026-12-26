from dataclasses import dataclass, field
from pathlib import Path

from databricks.sdk.common.types.fieldmask import FieldMask
from databricks.sdk.service.knowledge import Page, State

from medium_databricks_unity_ontology_agents.model.semantic import SemanticSpec
from medium_databricks_unity_ontology_agents.specs.domains import DomainSpec
from medium_databricks_unity_ontology_agents.utils.helpers import load_asset_attributes


@dataclass(kw_only=True)
class PageSpec(SemanticSpec):
    """
    A Databricks UC Page that defines a business term within a Domain

    :param path: the Markdown file containing the page title and body
    :param domain: the domain that owns the page
    """

    path: Path
    domain: DomainSpec
    title: str = field(init=False)
    body: str = field(init=False)
    description: str | None = field(init=False)

    def __post_init__(self) -> None:
        attributes = load_asset_attributes(path=self.path)
        if (
            self.path.suffix != ".md"
            or not attributes["title"]
            or not attributes["body"]
        ):
            raise ValueError(f"{self.path} requires a Markdown title and body")

        self.title = attributes["title"]
        self.body = attributes["body"]
        self.description = attributes.get("description")

        if self.ws_client is None:
            self.ws_client = self.domain.ws_client
        super().__post_init__()

    def find(self) -> Page | None:
        """
        Looks up a Page within the Domain

        :returns: the matching Page
        """
        # Retrieves domain
        domain = self.domain.find()
        if domain is None:
            return None

        # Retrieves matching pages
        pages = self.ws_client.knowledge.list_pages(filter=f'domain = "{domain.name}"')

        # Draft titles can repeat, never publish an arbitrary match
        matches = [
            page
            for page in pages
            if page.display_name == self.title and page.domain == domain.name
        ]
        if len(matches) > 1:
            raise ValueError(f"Multiple pages named {self.title} in {domain.name}")
        return matches[0] if matches else None

    def create(self) -> Page:
        """
        Publishes the configured glossary, overwriting an existing page's content

        :returns: the published page
        :raises RuntimeError: if the domain does not exist
        """
        existing = self.find()
        if existing is not None:
            return self._publish_existing(page=existing)

        domain = self.domain.find()
        if domain is None:
            raise RuntimeError("Create the domain before the Page")

        return self.ws_client.knowledge.create_page(
            page=Page(
                domain=domain.name,
                display_name=self.title,
                body=self.body,
                description=self.description,
                state=State.PUBLISHED,
            )
        )

    def _publish_existing(self, *, page: Page) -> Page:
        """
        Overwrites the body, description and state with the file contents

        :param page: the matching page returned by the domain listing
        :returns: the updated page or the unchanged published page
        """
        api = self.ws_client.knowledge

        # The listing contains metadata only
        # Read the current fields before patching.
        current = api.get_page(name=page.name)
        desired = {
            "body": self.body,
            "state": State.PUBLISHED,
            **({"description": self.description} if self.description else {}),
        }

        fields = [
            key for key, value in desired.items() if getattr(current, key) != value
        ]
        if not fields:
            return current

        return api.update_page(
            name=page.name,
            page=Page(name=page.name, **{key: desired[key] for key in fields}),
            update_mask=FieldMask(field_mask=fields),
        )
