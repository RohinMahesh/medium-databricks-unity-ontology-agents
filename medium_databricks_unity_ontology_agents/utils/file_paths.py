from pathlib import Path

TABLE_SPEC_CATALOG = "medium_articles"
TABLE_SPEC_SCHEMA = "bakehouse"

TABLE_SPEC_MAPPING = {
    "samples.bakehouse.sales_customers": f"{TABLE_SPEC_CATALOG}.{TABLE_SPEC_SCHEMA}.customers",
    "samples.bakehouse.sales_transactions": f"{TABLE_SPEC_CATALOG}.{TABLE_SPEC_SCHEMA}.transactions",
    "samples.bakehouse.sales_franchises": f"{TABLE_SPEC_CATALOG}.{TABLE_SPEC_SCHEMA}.franchises",
    "samples.bakehouse.media_customer_reviews": f"{TABLE_SPEC_CATALOG}.{TABLE_SPEC_SCHEMA}.reviews",
}
GENIE_RAW_AGENT_TABLES = list(TABLE_SPEC_MAPPING.values())

PACKAGE_DIR = Path(__file__).resolve().parents[1]
DOMAINS_DIR = PACKAGE_DIR / "domains"
PAGES_DIR = PACKAGE_DIR / "pages"
SALES_DOMAIN_FILE = DOMAINS_DIR / "sales.yaml"
FEEDBACK_DOMAIN_FILE = DOMAINS_DIR / "feedback.yaml"
SALES_PAGE_FILE = PAGES_DIR / "sales.md"
FEEDBACK_PAGE_FILE = PAGES_DIR / "feedback.md"
METRICS_DIR = PACKAGE_DIR / "metrics"
DATA_DIR = PACKAGE_DIR.parent / "data"

REPORTS_DIR = PACKAGE_DIR.parent / "reports"
BENCHMARK_CASES = DATA_DIR / "benchmark.csv"

BAKEHOUSE_NAMESPACE = f"{TABLE_SPEC_CATALOG}.{TABLE_SPEC_SCHEMA}"
SALES_VIEW_FILES = {
    f"{BAKEHOUSE_NAMESPACE}.sales_line_metrics": METRICS_DIR / "sales_metrics.yaml",
    f"{BAKEHOUSE_NAMESPACE}.basket_metrics": METRICS_DIR / "basket_metrics.yaml",
    f"{BAKEHOUSE_NAMESPACE}.customer_metrics": METRICS_DIR / "customer_metrics.yaml",
}
FEEDBACK_VIEW_FILES = {
    f"{BAKEHOUSE_NAMESPACE}.feedback_metrics": METRICS_DIR / "review_metrics.yaml",
    f"{BAKEHOUSE_NAMESPACE}.franchise_metrics": METRICS_DIR / "franchise_metrics.yaml",
}

ONTOLOGY_FILES = (
    (SALES_DOMAIN_FILE, SALES_PAGE_FILE, SALES_VIEW_FILES),
    (FEEDBACK_DOMAIN_FILE, FEEDBACK_PAGE_FILE, FEEDBACK_VIEW_FILES),
)
METRIC_VIEW_FILES = {
    name: path for _, _, views in ONTOLOGY_FILES for name, path in views.items()
}
GENIE_METRIC_AGENT_TABLES = list(METRIC_VIEW_FILES)
