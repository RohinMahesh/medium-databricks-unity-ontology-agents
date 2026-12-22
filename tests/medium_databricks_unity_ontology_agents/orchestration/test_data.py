from unittest.mock import Mock

import pytest

from medium_databricks_unity_ontology_agents.model import orchestrators
from medium_databricks_unity_ontology_agents.orchestration.data import (
    SampleDataCreation,
)
from medium_databricks_unity_ontology_agents.specs.tables import SampleDataSpec


@pytest.mark.parametrize("custom", [True, False])
def test_post_init(custom, ws_client):
    if not custom:
        creator = SampleDataCreation()
        assert isinstance(creator.sample_data_spec, SampleDataSpec)
        assert creator.sample_data_spec.ws_client is ws_client
        assert ws_client.mock_calls == []
        return
    spec = Mock(spec=SampleDataSpec)
    creator = SampleDataCreation(sample_data_spec=spec)
    assert creator.sample_data_spec is spec
    assert creator.logger.name == orchestrators.__name__
    spec.create.assert_not_called()


@pytest.mark.parametrize("fails", [False, True])
def test_create_assets(fails):
    spec = Mock(spec=SampleDataSpec)
    creator = SampleDataCreation(sample_data_spec=spec)
    if fails:
        spec.create.side_effect = RuntimeError("SQL failed")
        with pytest.raises(RuntimeError, match="SQL failed"):
            creator.create_assets()
    else:
        assert creator.create_assets() is None
    spec.create.assert_called_once_with()
