"""Limits of the explanation module. A cap set to None is not applied."""

MAX_CORRECTIONS = 2

# What the models receive (see facts.py).
MAX_PATHWAYS: int | None = 25
MAX_COMMON_GENES: int | None = 5
MAX_RECURRING_GENES: int | None = 10

# A gene is "recurring" with at least this many pathways and cell types.
MIN_RECURRING_PATHWAYS = 3
MIN_RECURRING_CELL_TYPES = 2

# Time, in seconds.
TIME_BUDGET_SECONDS = 60
GENERATOR_TIMEOUT_SECONDS = 25
JUDGE_TIMEOUT_SECONDS = 20
MIN_CALL_SECONDS = 10  # A call is not started with less time than this left.
RETRY_WAIT_SECONDS = 1

MAX_OUTPUT_TOKENS = 2500  # Reasoning included. Doubled to retry an invalid answer.
MAX_PARALLEL_CALLS = 3  # 1 writes the sections one after another.

# MLflow traces of every explanation (see tracing.py).
TRACING_ENABLED = True
MLFLOW_EXPERIMENT = "explanations"