DATABRICKS_TIMEOUT = 50

MLFLOW_EXPERIMENT_NAME = "genie-ontology-benchmark"

GENIE_RAW_AGENT_DISPLAY_NAME: str = "Bakehouse Vocabulary A"
GENIE_METRIC_AGENT_DISPLAY_NAME: str = "Bakehouse Vocabulary B"

_BENCHMARK_DESCRIPTION = "Answers Bakehouse sales and customer feedback questions."
GENIE_RAW_AGENT_DESCRIPTION = _BENCHMARK_DESCRIPTION
GENIE_METRIC_AGENT_DESCRIPTION = _BENCHMARK_DESCRIPTION
GENIE_MCP_CONNECTION_NAME = "system.ai.genie_one_mcp"

TERMINAL_EVENTS = ("response.completed", "response.failed", "response.incomplete")

_RESULT_COLUMNS = (
    "agent",
    "trial",
    "case_id",
    "category",
    "question",
    "expected",
    "status",
    "value",
    "seconds",
    "sql",
    "answer",
    "error",
)
