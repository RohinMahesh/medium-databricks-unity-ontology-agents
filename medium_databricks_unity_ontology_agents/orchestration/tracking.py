from dataclasses import dataclass
from pathlib import Path
from typing import Any

import mlflow
from databricks.sdk import WorkspaceClient

from medium_databricks_unity_ontology_agents.utils.constants import (
    _RESULT_COLUMNS,
    MLFLOW_EXPERIMENT_NAME,
)
from medium_databricks_unity_ontology_agents.utils.helpers import create_logger


@dataclass(kw_only=True)
class MlflowTracker:
    """
    Logs a finished benchmark report to a Databricks MLflow experiment

    :param ws_client: the workspace client used to resolve the current user
    :param experiment_name: absolute workspace path, defaulting to a folder under the current user
    """

    ws_client: WorkspaceClient
    experiment_name: str | None = None

    def __post_init__(self) -> None:
        self.logger = create_logger(name=__name__)

    def _resolve_experiment_name(self) -> str:
        """
        Databricks requires an absolute workspace path for experiments

        :returns: the configured name or a path under the current user's folder
        """
        if self.experiment_name:
            return self.experiment_name
        user = self.ws_client.current_user.me().user_name
        return f"/Users/{user}/{MLFLOW_EXPERIMENT_NAME}"

    @staticmethod
    def build_metrics(*, report: dict[str, Any]) -> dict[str, float]:
        """
        Flattens the per-agent summaries into MLflow metrics

        :param report: the benchmark report
        :returns: metrics named <agent>.<metric> and <agent>.<category>.accuracy, skipping missing values
        """
        metrics: dict[str, float] = {}
        for agent, summary in report["summary"].items():
            for name in (
                "accuracy",
                "value_accuracy",
                "mean_latency_seconds",
                "consistency",
                "attempts",
                "correct",
                "errors",
            ):
                if summary.get(name) is not None:
                    metrics[f"{agent}.{name}"] = float(summary[name])
            for category, scores in summary["by_category"].items():
                metrics[f"{agent}.{category}.accuracy"] = float(scores["accuracy"])
        return metrics

    @staticmethod
    def build_table(*, report: dict[str, Any]) -> dict[str, list[Any]]:
        """
        Converts the attempts into columns with one value per attempt

        :param report: the benchmark report
        :returns: columns for mlflow.log_table
        """
        table: dict[str, list[Any]] = {column: [] for column in _RESULT_COLUMNS}
        for row in report["results"]:
            for column in _RESULT_COLUMNS:
                value = row.get(column)
                # Lists of generated SQL and text become one reviewable string
                if isinstance(value, list):
                    value = "\n\n".join(value)
                table[column].append(value)
        return table

    def log_report(self, *, report: dict[str, Any], path: Path) -> str:
        """
        Logs parameters, metrics, the results table and the JSON report as one run

        :param report: the benchmark report
        :param path: the local JSON report saved for this run
        :returns: the MLflow run ID
        """
        mlflow.set_tracking_uri("databricks")
        mlflow.set_experiment(self._resolve_experiment_name())
        with mlflow.start_run(run_name=f"benchmark-{report['started_utc']}") as run:
            mlflow.log_params(
                {
                    "started_utc": report["started_utc"],
                    "raw_agent_id": report["agents"]["raw"],
                    "metric_agent_id": report["agents"]["metric"],
                    "raw_sources": ",".join(report["sources"]["raw"]),
                    "metric_sources": ",".join(report["sources"]["metric"]),
                    "questions": sum(report["category_counts"].values()),
                    "repetitions": len(
                        {
                            _result["trial"]
                            for _result in report["results"]
                            if "trial" in _result
                        }
                    ),
                }
            )
            mlflow.log_metrics(self.build_metrics(report=report))
            mlflow.log_table(
                data=self.build_table(report=report), artifact_file="results.json"
            )
            mlflow.log_artifact(str(path))
            self.logger.info("Logged benchmark to MLflow run %s", run.info.run_id)
            return run.info.run_id
