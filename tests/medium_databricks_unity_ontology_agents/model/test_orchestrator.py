from unittest.mock import Mock

from medium_databricks_unity_ontology_agents.model import orchestrators


class ConcreteOrchestrator(orchestrators.OrchestratorAsset):
    create_assets = Mock()


def test_post_init():
    orchestrator = ConcreteOrchestrator()
    assert orchestrator.logger.name == orchestrators.__name__
