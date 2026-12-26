from unittest.mock import Mock, call

import pytest
from databricks.sdk.errors import NotFound
from databricks.sdk.service.catalog import TableExistsResponse

from medium_databricks_unity_ontology_agents.specs.tables import SampleDataSpec
from medium_databricks_unity_ontology_agents.utils.file_paths import (
    GENIE_RAW_AGENT_TABLES,
    TABLE_SPEC_CATALOG,
    TABLE_SPEC_MAPPING,
    TABLE_SPEC_SCHEMA,
)


@pytest.mark.parametrize(
    "overrides, error",
    [
        ({}, None),
        ({"table_mapping": {}}, "at least one"),
        ({"table_mapping": ["a.b.c"]}, "at least one"),
        ({"table_mapping": {"a.b.c": "bad;name"}}, "destination"),
        ({"table_mapping": {"a.b.c": "x.y.z", "a.b.d": "X.Y.Z"}}, "distinct"),
        ({"table_mapping": {"b.c": "x.y.z"}}, "source"),
        ({"table_mapping": {"a.b.c": "x.y.z", "a.b.d; SELECT 1": "x.y.d"}}, "source"),
    ],
)
def test_post_init(ws_client, overrides, error):
    if error:
        with pytest.raises(ValueError, match=error):
            SampleDataSpec(ws_client=ws_client, **overrides)
        ws_client.statement_execution.execute_statement.assert_not_called()
        return

    spec = SampleDataSpec(ws_client=ws_client)
    assert GENIE_RAW_AGENT_TABLES == list(TABLE_SPEC_MAPPING.values())
    assert spec.table_mapping == TABLE_SPEC_MAPPING
    assert spec.table_mapping is not TABLE_SPEC_MAPPING


@pytest.mark.parametrize(
    "missing, expected", [(None, True), (False, False), (NotFound("missing"), False)]
)
def test_find(ws_client, missing, expected):
    spec = SampleDataSpec(ws_client=ws_client)
    lookup = ws_client.tables.exists
    responses = [TableExistsResponse(table_exists=True) for _ in TABLE_SPEC_MAPPING]
    if missing is not None:
        responses[-1] = (
            missing
            if isinstance(missing, NotFound)
            else TableExistsResponse(table_exists=False)
        )
    lookup.side_effect = responses

    assert spec.find() is expected
    assert lookup.call_args_list == [
        call(full_name=destination) for destination in TABLE_SPEC_MAPPING.values()
    ]


@pytest.mark.parametrize(
    "mapping,catalogs,schemas,fail_at",
    [
        (
            TABLE_SPEC_MAPPING,
            [TABLE_SPEC_CATALOG],
            [f"{TABLE_SPEC_CATALOG}.{TABLE_SPEC_SCHEMA}"],
            failure,
        )
        for failure in (None, 1, 4)
    ]
    + [
        (
            {"demo.sales.raw_orders": "other.test.orders"},
            ["other"],
            ["other.test"],
            None,
        ),
        (
            {"a.b.c": "x.y.one", "a.b.d": "x.z.two", "a.b.e": "other.y.three"},
            ["x", "other"],
            ["x.y", "x.z", "other.y"],
            None,
        ),
    ],
)
def test_create(ws_client, mapping, catalogs, schemas, fail_at):
    spec = SampleDataSpec(ws_client=ws_client, table_mapping=mapping)
    spec._execute_sql = Mock()
    expected = [
        call(statement=f"CREATE CATALOG IF NOT EXISTS {name}") for name in catalogs
    ]
    expected.extend(
        call(statement=f"CREATE SCHEMA IF NOT EXISTS {name}") for name in schemas
    )
    expected.extend(
        call(
            statement=f"CREATE TABLE IF NOT EXISTS {destination} AS SELECT * FROM {source}"
        )
        for source, destination in mapping.items()
    )

    if fail_at:
        spec._execute_sql.side_effect = [None] * (fail_at - 1) + [
            RuntimeError("SQL failed")
        ]
        with pytest.raises(RuntimeError, match="SQL failed"):
            spec.create()
    else:
        assert spec.create() is None
    assert spec._execute_sql.call_args_list == expected[:fail_at]
