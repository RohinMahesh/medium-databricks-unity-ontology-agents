import argparse
import json
from pathlib import Path

from medium_databricks_unity_ontology_agents.orchestration.benchmark import (
    GenieBenchmark,
)
from medium_databricks_unity_ontology_agents.orchestration.tracking import (
    MlflowTracker,
)
from medium_databricks_unity_ontology_agents.utils.helpers import create_logger
from run_scripts.create_agents import build_agent_specs

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Compare the deployed raw table and metric view Genie agents.",
        argument_default=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--cases",
        type=Path,
        help="CSV or JSON answer key (default: data/benchmark.csv)",
    )
    parser.add_argument(
        "--repetitions", type=int, help="Trials per question per agent (default: 1)"
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="New JSON report path (default: timestamped file in reports/)",
    )
    parser.add_argument(
        "--no-mlflow",
        action="store_true",
        default=False,
        help="Skip logging the run to a Databricks MLflow experiment",
    )

    options = vars(parser.parse_args())
    skip_mlflow = options.pop("no_mlflow")
    logger = create_logger(name="evaluate_agents")
    try:
        specs = build_agent_specs()
        tracker = (
            None if skip_mlflow else MlflowTracker(ws_client=specs["raw"].ws_client)
        )
        benchmark = GenieBenchmark(
            raw_agent=specs["raw"],
            metric_agent=specs["metric"],
            tracker=tracker,
            **options,
        )
        report, path = benchmark.run()
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    logger.info(json.dumps(report["summary"], indent=2))
    logger.info(f"Report: {path}")
