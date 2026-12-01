"""Limits of the explanation module. A cap set to None is not applied."""

MAX_CORRECTIONS = 2

# Saved explanations (see database.py). Raise the version to ignore the saved ones, for
# example after changing the prompts. Only the latest ones of each dataset are kept.
CACHE_VERSION = 1
MAX_CACHED_EXPLANATIONS_PER_DATASET = 20

# What the models receive (see facts.py).
MAX_PATHWAYS: int | None = 25
MAX_COMMON_GENES: int | None = 5
MAX_RECURRING_GENES: int | None = 10

# A gene is "recurring" with at least this many pathways and cell types.
MIN_RECURRING_PATHWAYS = 3
MIN_RECURRING_CELL_TYPES = 2

# Time, in seconds.
TIME_BUDGET_SECONDS = 60
GENERATOR_TIMEOUT_SECONDS = 30
FULL_GENERATOR_TIMEOUT_SECONDS = 35
JUDGE_TIMEOUT_SECONDS = 20
MIN_CALL_SECONDS = 10  # A call is not started with less time than this left.
RETRY_WAIT_SECONDS = 2
MAX_TRANSIENT_RETRIES = 2
MAX_BACKOFF_SECONDS = 8.0

MAX_OUTPUT_TOKENS = 2500  # Reasoning included. Doubled to retry an invalid answer.
SECTION_OUTPUT_TOKENS: dict[str, int] = {
    "summary": 800,
    "similarities": 1200,
    "differences": 1800,
    "common_genes": 1200,
}
FULL_OUTPUT_TOKENS = 3200
JUDGE_OUTPUT_TOKENS = 4000

MAX_PARALLEL_CALLS = 3  # 1 writes the sections one after another.
FALLBACK_ERROR_KINDS = ("rate_limit", "unavailable", "invalid_output")

# MLflow traces of every explanation (see tracing.py).
TRACING_ENABLED = True
MLFLOW_EXPERIMENT = "explanations"