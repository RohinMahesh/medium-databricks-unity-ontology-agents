import os
from unittest.mock import patch

import pytest

# Prevent module-level load_dotenv() from reading local credentials during collection.
os.environ["PYTHON_DOTENV_DISABLED"] = "1"


@pytest.fixture(autouse=True)
def workspace_client(monkeypatch):
    monkeypatch.setenv("DATABRICKS_HOST", "https://workspace.invalid")
    monkeypatch.setenv("DATABRICKS_TOKEN", "test-token")
    monkeypatch.setenv("DATABRICKS_WAREHOUSE_ID", "test-warehouse")
    with patch(
        "medium_databricks_unity_ontology_agents.model.semantic.WorkspaceClient",
        autospec=True,
    ) as client:
        yield client


@pytest.fixture
def ws_client(workspace_client):
    return workspace_client.return_value
