import pytest
import yaml
from databricks.sdk.common.types.fieldmask import FieldMask
from databricks.sdk.errors import AlreadyExists, PermissionDenied, ResourceAlreadyExists
from databricks.sdk.service.domains import Domain
from databricks.sdk.service.tags import TagPolicy

from medium_databricks_unity_ontology_agents.specs.domains import DomainSpec
from medium_databricks_unity_ontology_agents.utils.file_paths import SALES_DOMAIN_FILE

SALES = yaml.safe_load(SALES_DOMAIN_FILE.read_text(encoding="utf-8"))
TAG_KEY = SALES["tag_key"]
DESCRIPTION = SALES["description"]


@pytest.mark.parametrize(
    "content, valid",
    [
        (SALES_DOMAIN_FILE.read_text(encoding="utf-8"), True),
        ("", False),
        ("[bad", False),
        ("- item", False),
        ("tag_key: sales", False),
        ("description: valid", False),
        ("tag_key: 3\ndescription: valid", False),
        ("tag_key: sales\ndescription: ' '", False),
        ("tag_key: sales\ndescription: valid\nws_client: other", False),
    ],
)
def test_post_init(tmp_path, ws_client, content, valid):
    path = tmp_path / SALES_DOMAIN_FILE.name
    path.write_text(content, encoding="utf-8")
    if not valid:
        with pytest.raises(ValueError, match=path.name):
            DomainSpec(path=path, ws_client=ws_client)
        return
    spec = DomainSpec(path=path, ws_client=ws_client)
    assert spec.path == path
    assert spec.tag_key == TAG_KEY
    assert spec.description == DESCRIPTION
    assert spec.ws_client is ws_client


@pytest.fixture
def domain(ws_client):
    return DomainSpec(path=SALES_DOMAIN_FILE, ws_client=ws_client)


@pytest.mark.parametrize("matches", [True, False])
def test_find(domain, ws_client, matches):
    match = Domain(tag_key=TAG_KEY)
    other = Domain(tag_key=f"{TAG_KEY}_other")
    ws_client.domains.list_domains.return_value = [other, match] if matches else [other]

    assert domain.find() is (match if matches else None)
    ws_client.domains.list_domains.assert_called_once_with()


@pytest.mark.parametrize(
    "existing_description, tag_error",
    [
        (DESCRIPTION, None),
        ("Outdated", None),
        (None, AlreadyExists),
        (None, ResourceAlreadyExists),
        (None, PermissionDenied),
    ],
)
def test_create(domain, ws_client, existing_description, tag_error):
    tag = ws_client.tag_policies.create_tag_policy
    if tag_error:
        tag.side_effect = tag_error("tag creation failed")
    domains = ws_client.domains
    exists = existing_description is not None
    existing = Domain(
        tag_key=TAG_KEY, name="domains/123", description=existing_description
    )
    domains.list_domains.return_value = [existing] if exists else []

    if tag_error is PermissionDenied:
        with pytest.raises(PermissionDenied):
            domain.create()
        domains.create_domain.assert_not_called()
        return

    result = domain.create()
    tag.assert_called_once_with(tag_policy=TagPolicy(tag_key=TAG_KEY))
    if not exists:
        assert result is domains.create_domain.return_value
        domains.create_domain.assert_called_once_with(
            domain=Domain(tag_key=TAG_KEY, description=DESCRIPTION)
        )
        domains.update_domain.assert_not_called()
    elif existing_description == DESCRIPTION:
        assert result is existing
        domains.create_domain.assert_not_called()
        domains.update_domain.assert_not_called()
    else:
        assert result is domains.update_domain.return_value
        domains.update_domain.assert_called_once_with(
            name="domains/123",
            domain=Domain(tag_key=TAG_KEY, name="domains/123", description=DESCRIPTION),
            update_mask=FieldMask(field_mask=["description"]),
        )
