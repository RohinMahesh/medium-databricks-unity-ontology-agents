from unittest.mock import Mock, call

import pytest
from databricks.sdk.errors import NotFound
from databricks.sdk.service.catalog import TableInfo, TableType

from medium_databricks_unity_ontology_agents.specs.domains import DomainSpec
from medium_databricks_unity_ontology_agents.specs.views import MetricViewSpec
from medium_databricks_unity_ontology_agents.utils.file_paths import (
    BAKEHOUSE_NAMESPACE,
    METRIC_VIEW_FILES,
    METRICS_DIR,
    ONTOLOGY_FILES,
)


@pytest.fixture(
    params=[
        (name, domain_path)
        for domain_path, _, views in ONTOLOGY_FILES
        for name in views
    ]
)
def view(ws_client, request):
    name, domain_path = request.param
    return MetricViewSpec(
        full_name=name,
        path=METRIC_VIEW_FILES[name],
        domain=DomainSpec(path=domain_path, ws_client=ws_client),
    )


@pytest.mark.parametrize("empty", [False, True])
def test_post_init(view, ws_client, tmp_path, empty):
    if empty:
        path = tmp_path / view.path.name
        path.write_text("  ", encoding="utf-8")
        with pytest.raises(ValueError, match=path.name):
            MetricViewSpec(path=path, full_name=view.full_name, domain=view.domain)
        return
    assert view.path == METRIC_VIEW_FILES[view.full_name]
    assert view.ws_client is ws_client
    assert METRIC_VIEW_FILES[view.full_name].parent == METRICS_DIR
    assert "{namespace}" not in view.definition
    assert view.definition.endswith("\n")
    assert BAKEHOUSE_NAMESPACE in view.definition
    assert view.domain.ws_client is ws_client


@pytest.mark.parametrize("table_type", [TableType.METRIC_VIEW, TableType.MANAGED, None])
def test_find(view, ws_client, table_type):
    get = ws_client.tables.get
    if table_type is None:
        get.side_effect = NotFound("missing")
    else:
        get.return_value = TableInfo(table_type=table_type)

    assert view.find() is (
        get.return_value if table_type == TableType.METRIC_VIEW else None
    )
    get.assert_called_once_with(full_name=view.full_name)


@pytest.mark.parametrize("exists", [False, True])
def test_create(view, exists):
    metadata = TableInfo(full_name=view.full_name, table_type=TableType.METRIC_VIEW)
    operations = Mock()
    operations.find.return_value = metadata
    view.find = operations.find
    view._execute_sql = operations.execute
    assert view.create() is metadata
    assert operations.mock_calls == [
        call.execute(
            statement=f"CREATE OR REPLACE VIEW {view.full_name}\nWITH METRICS LANGUAGE YAML AS $$\n{view.definition}$$"
        ),
        call.execute(
            statement=f"ALTER VIEW {view.full_name} SET TAGS ('{view.domain.tag_key}' = '')"
        ),
        call.find(),
    ]
