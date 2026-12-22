from unittest.mock import Mock

import pytest
import yaml
from databricks.sdk.common.types.fieldmask import FieldMask
from databricks.sdk.service.domains import Domain
from databricks.sdk.service.knowledge import Page, State

from medium_databricks_unity_ontology_agents.specs.domains import DomainSpec
from medium_databricks_unity_ontology_agents.specs.pages import PageSpec
from medium_databricks_unity_ontology_agents.utils.file_paths import (
    SALES_DOMAIN_FILE,
    SALES_PAGE_FILE,
)

_, HEADER, CONTENT = SALES_PAGE_FILE.read_text(encoding="utf-8").split("---\n", 2)
DESCRIPTION = yaml.safe_load(HEADER)["description"]
HEADING, BODY = CONTENT.split("\n", 1)
TITLE = HEADING.removeprefix("# ").strip()
BODY = BODY.strip()


@pytest.mark.parametrize(
    "content, valid",
    [
        (SALES_PAGE_FILE.read_text(encoding="utf-8"), True),
        ("", False),
        ("Title\nBody", False),
        ("## Title\nBody", False),
        ("#  \nBody", False),
        ("# Title\n  ", False),
    ],
)
def test_post_init(tmp_path, domain, ws_client, content, valid):
    path = tmp_path / SALES_PAGE_FILE.name
    path.write_text(content, encoding="utf-8")
    if not valid:
        with pytest.raises(ValueError, match=path.name):
            PageSpec(path=path, domain=domain)
        return
    page = PageSpec(path=path, domain=domain)
    assert page.path == path
    assert page.title == TITLE
    assert page.body == BODY
    assert page.description == DESCRIPTION
    assert page.domain is domain
    assert page.ws_client is ws_client


@pytest.fixture
def domain(ws_client):
    spec = DomainSpec(path=SALES_DOMAIN_FILE, ws_client=ws_client)
    spec.find = Mock(return_value=Domain(tag_key=spec.tag_key, name="domains/123"))
    return spec


@pytest.fixture
def page(ws_client, domain):
    return PageSpec(path=SALES_PAGE_FILE, domain=domain, ws_client=ws_client)


@pytest.mark.parametrize(
    "scenario", ["missing domain", "no match", "match", "duplicate"]
)
def test_find(page, domain, ws_client, scenario):
    list_pages = ws_client.knowledge.list_pages
    if scenario == "missing domain":
        domain.find.return_value = None
        assert page.find() is None
        list_pages.assert_not_called()
        return
    name = domain.find.return_value.name
    pages = [
        Page(display_name=TITLE, domain="domains/other"),
        Page(display_name=f"{TITLE}_other", domain=name),
    ]
    expected = None
    if scenario == "match":
        expected = Page(display_name=TITLE, domain=name)
        pages.append(expected)
    if scenario == "duplicate":
        list_pages.return_value = [
            Page(display_name=TITLE, domain=name) for _ in range(2)
        ]
        with pytest.raises(ValueError, match="Multiple pages"):
            page.find()
        return
    list_pages.return_value = pages

    assert page.find() is expected
    list_pages.assert_called_once_with(filter=f'domain = "{name}"')


@pytest.mark.parametrize("scenario", ["existing", "missing domain", "new"])
def test_create(page, domain, ws_client, scenario):
    existing = Page(display_name=TITLE) if scenario == "existing" else None
    page.find = Mock(return_value=existing)
    create = ws_client.knowledge.create_page
    if scenario == "missing domain":
        domain.find.return_value = None
        with pytest.raises(RuntimeError, match="Create the domain"):
            page.create()
        create.assert_not_called()
    elif existing:
        page._publish_existing = Mock()
        assert page.create() is page._publish_existing.return_value
        page._publish_existing.assert_called_once_with(page=existing)
        domain.find.assert_not_called()
        create.assert_not_called()
    else:
        assert page.create() is create.return_value
        create.assert_called_once_with(
            page=Page(
                display_name=TITLE,
                body=BODY,
                domain=domain.find.return_value.name,
                description=DESCRIPTION,
                state=State.PUBLISHED,
            )
        )


@pytest.mark.parametrize(
    "state, description, body, fields",
    [
        (State.DRAFT, "Old", "Old", ["body", "state", "description"]),
        (State.PUBLISHED, DESCRIPTION, "Old", ["body"]),
        (State.PUBLISHED, "Old", BODY, ["description"]),
        (State.DRAFT, DESCRIPTION, BODY, ["state"]),
        (State.PUBLISHED, DESCRIPTION, BODY, []),
    ],
)
def test_publish_existing(page, ws_client, state, description, body, fields):
    api = ws_client.knowledge
    listed = Page(name="pages/123", display_name=TITLE)
    current = Page(name=listed.name, state=state, description=description, body=body)
    api.get_page.return_value = current

    result = page._publish_existing(page=listed)

    api.get_page.assert_called_once_with(name=listed.name)
    if not fields:
        assert result is current
        api.update_page.assert_not_called()
        return
    assert result is api.update_page.return_value
    api.update_page.assert_called_once_with(
        name=listed.name,
        page=Page(
            name=listed.name,
            body=BODY if "body" in fields else None,
            state=State.PUBLISHED if "state" in fields else None,
            description=DESCRIPTION if "description" in fields else None,
        ),
        update_mask=FieldMask(field_mask=fields),
    )
