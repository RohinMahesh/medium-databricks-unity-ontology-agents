from dataclasses import dataclass, field
from pathlib import Path

from databricks.sdk.common.types.fieldmask import FieldMask
from databricks.sdk.errors import AlreadyExists, ResourceAlreadyExists
from databricks.sdk.service.domains import Domain
from databricks.sdk.service.tags import TagPolicy

from medium_databricks_unity_ontology_agents.model.semantic import SemanticSpec
from medium_databricks_unity_ontology_agents.utils.helpers import load_asset_attributes


@dataclass(kw_only=True)
class DomainSpec(SemanticSpec):
    """
    A Databricks UC Domain built on a governed tag

    :param path: the YAML file containing the governed tag key and domain description
    """

    path: Path
    tag_key: str = field(init=False)
    description: str = field(init=False)

    def __post_init__(self) -> None:
        attributes = load_asset_attributes(path=self.path)
        if set(attributes) != {"tag_key", "description"} or not all(
            value.strip() for value in attributes.values()
        ):
            raise ValueError(
                f"{self.path} must contain only nonempty tag_key and description strings"
            )
        self.tag_key = attributes["tag_key"]
        self.description = attributes["description"]
        super().__post_init__()

    def find(self) -> Domain | None:
        """
        Looks up a Domain by its tag key

        :returns: the matching Domain
        """
        return next(
            (
                _domain
                for _domain in self.ws_client.domains.list_domains()
                if _domain.tag_key == self.tag_key
            ),
            None,
        )

    def create(self) -> Domain:
        """
        Creates the governed tag and Domain, or updates the Domain description to match the YAML

        :returns: the Domain
        """
        try:
            self.ws_client.tag_policies.create_tag_policy(
                tag_policy=TagPolicy(tag_key=self.tag_key)
            )
        except (AlreadyExists, ResourceAlreadyExists):
            pass

        existing = self.find()
        if existing is None:
            return self.ws_client.domains.create_domain(
                domain=Domain(tag_key=self.tag_key, description=self.description)
            )
        if existing.description == self.description:
            return existing

        return self.ws_client.domains.update_domain(
            name=existing.name,
            domain=Domain(
                tag_key=self.tag_key, name=existing.name, description=self.description
            ),
            update_mask=FieldMask(field_mask=["description"]),
        )
