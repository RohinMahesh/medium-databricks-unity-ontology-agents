import os
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from time import monotonic, sleep

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementState
from dotenv import load_dotenv

from medium_databricks_unity_ontology_agents.utils.constants import DATABRICKS_TIMEOUT
from medium_databricks_unity_ontology_agents.utils.helpers import create_logger

load_dotenv()


@dataclass(kw_only=True)
class SemanticSpec(ABC):
    """
    Abstracted class for Databricks Unity Catalog

    :param ws_client: the Databricks Workspace Client
    """

    ws_client: WorkspaceClient = None

    def __post_init__(self) -> None:
        self.logger = create_logger(name=__name__)
        self.databricks_host = os.getenv("DATABRICKS_HOST")
        self.databricks_token = os.getenv("DATABRICKS_TOKEN")
        self.databricks_warehouse_id = os.getenv("DATABRICKS_WAREHOUSE_ID")

        if self.ws_client is None:
            self.ws_client = self._create_workspace_client()

    def _create_workspace_client(self) -> WorkspaceClient:
        """
        Creates Databricks workspace client

        :returns: initialized workspace client
        """
        return WorkspaceClient(host=self.databricks_host, token=self.databricks_token)

    def _execute_sql(self, statement: str) -> None:
        """
        Executes a SQL statement against SQL Warehouse

        :param statement: the SQL statement for execution
        """
        if statement.strip() == "":
            raise ValueError("You must provide a valid SQL statement!")

        # Databricks caps the synchronous wait at 50 seconds
        # Poll if warehouse startup or a table copy takes longer
        execution = self.ws_client.statement_execution
        deadline = monotonic() + DATABRICKS_TIMEOUT
        result = execution.execute_statement(
            warehouse_id=self.databricks_warehouse_id,
            statement=statement,
            wait_timeout=f"{min(DATABRICKS_TIMEOUT, 50)}s",
        )

        # Poll for completion
        while result.status.state in (StatementState.PENDING, StatementState.RUNNING):
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError(
                    f"SQL statement {result.statement_id} is still pending or running"
                )
            sleep(min(2, remaining))
            result = execution.get_statement(statement_id=result.statement_id)

        if result.status.state != StatementState.SUCCEEDED:
            _error = (
                result.status.error.message
                if result.status.error
                else result.status.state
            )
            raise RuntimeError(f"Error executing SQL statement: {_error}")

    def _create_uuid(self) -> uuid.UUID:
        """
        Creates UUID

        :returns: the created UUID
        """
        return uuid.uuid4()

    @abstractmethod
    def find(self) -> object | None:
        """
        Finds and returns the existing object
        """

    @abstractmethod
    def create(self) -> object | None:
        """
        Creates Databricks Unity Catalog resource
        """

    def validate(self) -> bool:
        """
        Validates the resource exists or not

        :returns: a value of 'True' or 'False' for find() call
        """
        resource = self.find()
        return resource is not None and resource is not False
