"""MLflow traces: every explanation with its steps, model calls, tokens and times.

MLflow is a development dependency: without it, nothing is traced.
"""

import logging
import os
from importlib.util import find_spec

from src.explanation import config
from src.paths import APP_DATA_DIR

logger = logging.getLogger(__name__)


def enable_tracing():
    """Records the explanations from now on. A problem with MLflow does not stop the application.

    The traces stay in the application data folder, unless MLFLOW_TRACKING_URI is set.
    """

    if not config.TRACING_ENABLED or find_spec("mlflow") is None:
        return

    try:
        # MLflow sends usage data of its own by default. Set it before the import.
        os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")

        import mlflow

        if "MLFLOW_TRACKING_URI" not in os.environ:
            mlflow.set_tracking_uri(f"sqlite:///{(APP_DATA_DIR / 'mlflow.db').as_posix()}")

            if mlflow.get_experiment_by_name(config.MLFLOW_EXPERIMENT) is None:
                mlflow.create_experiment(
                    config.MLFLOW_EXPERIMENT,
                    artifact_location=(APP_DATA_DIR / "mlflow-artifacts").as_uri(),
                )

        mlflow.set_experiment(config.MLFLOW_EXPERIMENT)
        mlflow.langchain.autolog()
    except Exception:
        logger.warning("MLflow tracing could not be enabled.", exc_info=True)