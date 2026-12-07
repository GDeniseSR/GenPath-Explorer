"""Limits and tuning constants for the explanation module. A cap set to None is not applied."""

# Maximum number of automatic repair passes allowed per explanation.
MAX_CORRECTIONS = 2

# Saved explanations (see database.py). Raise the version to ignore the saved ones, for
# example after changing the prompts. Only the latest ones of each dataset are kept.
CACHE_VERSION = 4
MAX_CACHED_EXPLANATIONS_PER_DATASET = 20

# Maximum number of pathways included in the facts sent to the models (None = no cap).
MAX_PATHWAYS: int | None = 25

# Maximum number of common genes listed per pathway in the facts (None = no cap).
MAX_COMMON_GENES: int | None = 5

# Maximum number of recurring genes included in the facts sent to the models (None = no cap).
MAX_RECURRING_GENES: int | None = 10

# Minimum number of significant pathways a gene must appear in to qualify as "recurring".
MIN_RECURRING_PATHWAYS = 3

# Minimum number of distinct cell types a gene must appear in to qualify as "recurring".
MIN_RECURRING_CELL_TYPES = 2

# Total end-to-end wall-clock time budget (in seconds) for generating and judging an explanation.
TIME_BUDGET_SECONDS = 120

# Per-request timeout (in seconds) for a single-section generator call. A model that takes
# longer is NOT retried: it counts as a "timeout" error and the fallback chain takes over.
GENERATOR_TIMEOUT_SECONDS = 12

# Per-request timeout (in seconds) when generating all sections in a single call (e.g. Groq).
FULL_GENERATOR_TIMEOUT_SECONDS = 14

# Per-request timeout (in seconds) for the judge review call.
JUDGE_TIMEOUT_SECONDS = 14

# Minimum remaining time budget (in seconds) required to start a new model call or wait for a retry.
MIN_CALL_SECONDS = 6

# Seconds to wait before retrying an invalid/truncated answer, and the base of the backoff
# used to retry "unavailable" errors (if they are allowed to retry at all).
RETRY_WAIT_SECONDS = 2

# Retries on the same model after an invalid/truncated answer (the output token cap is doubled).
MAX_INVALID_OUTPUT_RETRIES = 1

# Retries on the same model after an "unavailable" error (provider down, overloaded, connection).
# 0 = go straight to the fallback. A timeout is never retried.
MAX_UNAVAILABLE_RETRIES = 0

# Upper bound (in seconds) for the exponential backoff between "unavailable" retries.
MAX_BACKOFF_SECONDS = 8.0

# Rate limits are retried only if the provider says how long to wait (Retry-After header or
# retry delay in the message) and that wait is at most this many seconds. With no such hint,
# or a longer one (e.g. a daily quota), there is no retry: the fallback takes over.
MAX_RATE_LIMIT_WAIT_SECONDS = 40.0

# Safety cap on rate-limit retries on the same model (the wait limit above does not bound them).
MAX_RATE_LIMIT_RETRIES = 2

# Default output token cap (including reasoning tokens) when no task-specific limit is passed.
# Doubled once when retrying an "invalid_output" (e.g. truncated) response.
MAX_OUTPUT_TOKENS = 2500

# Per-section output token caps (including reasoning tokens) for by-section generation.
SECTION_OUTPUT_TOKENS: dict[str, int] = {
    "summary": 800,
    "similarities": 1200,
    "differences": 1600,
    "common_genes": 1200,
}

# Output token cap (including reasoning tokens) when generating all 4 sections in one structured call.
FULL_OUTPUT_TOKENS = 3200

# Output token cap (including reasoning tokens) for the judge review call.
JUDGE_OUTPUT_TOKENS = 2500

# Maximum number of body sections generated concurrently in by-section mode (1 = sequential).
MAX_PARALLEL_CALLS = 3

# Provider error kinds that trigger falling back to an alternative model/provider.
FALLBACK_ERROR_KINDS = ("rate_limit", "unavailable", "timeout", "invalid_output", "too_large")

# Whether the data in the prompts (the facts)
# has the pathway, gene and cell_type tags. The models are always told to write them.
TAGS_IN_DATA: dict[str, bool] = {"pathway": False, "gene": False, "cell_type": False}

# Whether to record the explanation steps as MLflow traces when mlflow is installed.
TRACING_ENABLED = True

# Name of the MLflow experiment where explanation traces are stored.
MLFLOW_EXPERIMENT = "explanations"
