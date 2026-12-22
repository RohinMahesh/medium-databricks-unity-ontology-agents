import logging

import pytest

from medium_databricks_unity_ontology_agents.utils.file_paths import BAKEHOUSE_NAMESPACE
from medium_databricks_unity_ontology_agents.utils.helpers import (
    create_logger,
    load_asset_attributes,
)


@pytest.mark.parametrize(
    "name, level",
    [
        ("agent_logger", logging.INFO),
        ("debug_logger", logging.DEBUG),
        ("warning_logger", logging.WARNING),
    ],
)
def test_create_logger(name, level):
    logger = create_logger(name=name, level=level)

    handlers = logger.handlers.copy()
    assert create_logger(name=name, level=level) is logger
    assert logger.handlers == handlers
    assert logger.name == name
    assert logger.level == level
    assert not logger.propagate
    assert any(isinstance(h, logging.StreamHandler) for h in logger.handlers)


@pytest.mark.parametrize(
    "suffix, content, metric_view, expected",
    [
        (
            ".yaml",
            "tag_key: sales\ndescription: Sales",
            False,
            {"tag_key": "sales", "description": "Sales"},
        ),
        (
            ".md",
            "# Vocabulary\n\n**Term**\n\nDetails",
            False,
            {"title": "Vocabulary", "body": "**Term**\n\nDetails"},
        ),
        (
            ".yaml",
            "source: {namespace}.sales\n",
            True,
            {"definition": f"source: {BAKEHOUSE_NAMESPACE}.sales\n"},
        ),
        (".yaml", "[bad", False, None),
        (".yaml", "- item", False, None),
        (".yaml", "tag_key: 3", False, None),
        (
            ".md",
            "---\ndescription: Sales\n---\n# Terms\nBody",
            False,
            {"description": "Sales", "title": "Terms", "body": "Body"},
        ),
        (".md", "---\ndescription: Sales\n# Terms", False, None),
        (".md", "---\ndescription: [bad\n---\n# Terms", False, None),
        (".md", "---\ndescription: null\n---\n# Terms", False, None),
        (".md", "Missing heading", False, None),
        (".md", "# Title\nBody", True, None),
        (".txt", "Unsupported", False, None),
    ],
)
def test_load_asset_attributes(tmp_path, suffix, content, metric_view, expected):
    path = tmp_path / f"asset{suffix}"
    path.write_text(content, encoding="utf-8")
    if expected is None:
        with pytest.raises(ValueError, match=path.name):
            load_asset_attributes(path=path, metric_view=metric_view)
        return
    assert load_asset_attributes(path=path, metric_view=metric_view) == expected
