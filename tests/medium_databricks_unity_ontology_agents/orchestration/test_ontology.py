from unittest.mock import Mock, call

import pytest
import yaml

from medium_databricks_unity_ontology_agents.orchestration.ontology import (
    DatabricksUnityOntology,
)
from medium_databricks_unity_ontology_agents.utils.file_paths import (
    BAKEHOUSE_NAMESPACE,
    FEEDBACK_DOMAIN_FILE,
    FEEDBACK_PAGE_FILE,
    FEEDBACK_VIEW_FILES,
    METRIC_VIEW_FILES,
    SALES_DOMAIN_FILE,
    SALES_PAGE_FILE,
    SALES_VIEW_FILES,
)


@pytest.mark.parametrize("inject_client", [True, False])
def test_load_default_assets(workspace_client, ws_client, inject_client):
    ontology = (
        DatabricksUnityOntology(ws_client=ws_client)
        if inject_client
        else DatabricksUnityOntology()
    )
    assert ontology.ws_client is ws_client
    assert ontology.execution_list == [
        *ontology.domains,
        *ontology.metric_views,
        *ontology.pages,
    ]
    assert workspace_client.call_count == (0 if inject_client else 1)
    assert all(asset.ws_client is ws_client for asset in ontology.execution_list)
    assert len(ontology.domains) == len(ontology.pages) == 2
    assert [view.full_name for view in ontology.metric_views] == list(METRIC_VIEW_FILES)
    for domain_file, page_file, views in [
        (SALES_DOMAIN_FILE, SALES_PAGE_FILE, SALES_VIEW_FILES),
        (FEEDBACK_DOMAIN_FILE, FEEDBACK_PAGE_FILE, FEEDBACK_VIEW_FILES),
    ]:
        fields = yaml.safe_load(domain_file.read_text(encoding="utf-8"))
        domain = next(d for d in ontology.domains if d.tag_key == fields["tag_key"])
        assert domain.description == fields["description"]
        page = next(p for p in ontology.pages if p.domain is domain)
        _, header, markdown = page_file.read_text(encoding="utf-8").split("---\n", 2)
        assert page.description == yaml.safe_load(header)["description"]
        assert markdown.strip() == f"# {page.title}\n\n{page.body}"
        assert {
            v.full_name: v.definition
            for v in ontology.metric_views
            if v.domain is domain
        } == {
            name: path.read_text(encoding="utf-8").format(namespace=BAKEHOUSE_NAMESPACE)
            for name, path in views.items()
        }
    assert ws_client.mock_calls == []


@pytest.fixture
def assets():
    return Mock()


@pytest.fixture
def ontology_args(assets):
    return {
        "domains": [assets.domain],
        "pages": [assets.page],
        "metric_views": [assets.view],
    }


@pytest.mark.parametrize(
    "missing", [None, "domains", "pages", "metric_views", "all", "omitted"]
)
def test_post_init(assets, ontology_args, missing):
    if missing:
        if missing == "all":
            ontology_args = {"domains": [], "pages": [], "metric_views": []}
        elif missing == "omitted":
            del ontology_args["pages"]
        else:
            ontology_args[missing] = []
        with pytest.raises(
            ValueError, match="at least 1 Domain, Page, and Metric View"
        ):
            DatabricksUnityOntology(**ontology_args)
        return
    ontology = DatabricksUnityOntology(**ontology_args)
    assert ontology.execution_list == [assets.domain, assets.view, assets.page]


@pytest.mark.parametrize("multiple", [True, False])
def test_create_execution_list(assets, ontology_args, multiple):
    ontology = DatabricksUnityOntology(**ontology_args)
    expected = [assets.domain, assets.view, assets.page]
    if multiple:
        ontology.domains.append(assets.second_domain)
        ontology.metric_views.append(assets.second_view)
        ontology.pages.append(assets.second_page)
        expected = [
            assets.domain,
            assets.second_domain,
            assets.view,
            assets.second_view,
            assets.page,
            assets.second_page,
        ]

    assert ontology._create_execution_list() == expected


@pytest.mark.parametrize("view_fails", [False, True])
def test_create_assets(assets, ontology_args, view_fails):
    ontology = DatabricksUnityOntology(**ontology_args)
    expected = [call.domain.create(), call.view.create()]
    if view_fails:
        assets.view.create.side_effect = RuntimeError("view failed")
        with pytest.raises(RuntimeError, match="view failed"):
            ontology.create_assets()
    else:
        ontology.create_assets()
        expected.append(call.page.create())

    assert assets.mock_calls == expected
