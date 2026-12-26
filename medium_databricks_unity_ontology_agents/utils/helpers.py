import logging
from pathlib import Path

import yaml

from medium_databricks_unity_ontology_agents.utils.file_paths import BAKEHOUSE_NAMESPACE


def create_logger(name: str, level: int = logging.INFO) -> logging.Logger:
    """
    Creates a logger

    :param name: the name of the logger
    :param level: the logging level
    :returns: the logger object
    """
    logger = logging.getLogger(name=name)
    logger.setLevel(level)
    logger.propagate = False
    # All instances in a module share the same logger.
    if logger.handlers:
        return logger

    handler = logging.StreamHandler()
    formatter = logging.Formatter(
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )
    handler.setFormatter(formatter)

    logger.addHandler(handler)
    return logger


def load_asset_attributes(*, path: Path, metric_view: bool = False) -> dict[str, str]:
    """
    Loads the attributes of a domain, glossary page, or metric view

    :param path: the YAML or Markdown file containing the asset
    :param metric_view: preserve metric YAML as a SQL definition instead of parsing domain fields
    :returns: the attributes used to initialize the asset
    :raises ValueError: if the file format or contents are invalid
    """
    content = path.read_text(encoding="utf-8")

    # Load and process markdown files
    if path.suffix == ".md" and not metric_view:
        # YAML front matter supplies page metadata and stays out of the displayed body.
        metadata = {}
        if content.startswith("---\n"):
            header, separator, content = content[4:].partition("\n---\n")
            if not separator:
                raise ValueError(f"Unclosed page metadata in {path}")
            try:
                metadata = yaml.safe_load(header)
            except yaml.YAMLError as error:
                raise ValueError(f"Invalid page metadata in {path}") from error
            if (
                not isinstance(metadata, dict)
                or set(metadata) != {"description"}
                or not isinstance(metadata["description"], str)
                or not metadata["description"].strip()
            ):
                raise ValueError(f"Invalid page metadata in {path}")
            content = content.lstrip("\n")

        # Databricks stores the page title separately from its Markdown body
        heading, _, body = content.partition("\n")
        if not heading.startswith("# "):
            raise ValueError(f"{path} requires a '# Title' heading")
        return {**metadata, "title": heading[2:].strip(), "body": body.strip()}

    if path.suffix not in {".yaml", ".yml"}:
        raise ValueError(f"Unsupported asset format for {path}")

    if metric_view:
        # Preserve SQL indentation and literal braces in the metric YAML
        return {"definition": content.replace("{namespace}", BAKEHOUSE_NAMESPACE)}

    # Load and process YAML files
    try:
        attributes = yaml.safe_load(content)
    except yaml.YAMLError as error:
        raise ValueError(f"Invalid domain YAML in {path}") from error

    if not isinstance(attributes, dict) or not all(
        isinstance(key, str) and isinstance(value, str)
        for key, value in attributes.items()
    ):
        raise ValueError(f"{path} must contain a mapping of strings")
    return attributes
