# =====================================
# MLflow tracing
# - setup_mlflow_tracing(): connects to the MLflow server once at startup.
# - Traces are added with @mlflow.trace on the tools and PenAI calls.
#
# Same MLflow server as PenAI, but its own experiment (EXPERIMENT_NAME in .env).
# To follow one question in both: search tags.session_id = '<session_id>' in each experiment.
#
# If MLflow is turned off or can't be reached, tracing is switched off and the server keeps working.
# =====================================

import logging
import os

import mlflow
from mlflow.exceptions import MlflowException

from config import app_settings, mlflow_conn_settings

logger = logging.getLogger(__name__)


def setup_mlflow_tracing() -> None:
    if not app_settings.MLFLOW.ENABLED or not mlflow_conn_settings.TRACKING_URL:
        # Required: turn tracing fully off. Otherwise @mlflow.trace still records every call and,
        # with no MLflow server set, MLflow saves it to a local folder (./mlruns) by default.
        mlflow.tracing.disable()
        logger.info("MLflow tracing is off")
        return

    # MLflow's defaults retry for minutes when the server is down, which would block startup
    os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", str(app_settings.MLFLOW.REQUEST_TIMEOUT))
    os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", str(app_settings.MLFLOW.MAX_RETRIES))

    try:
        mlflow.set_tracking_uri(mlflow_conn_settings.TRACKING_URL)
        mlflow.set_experiment(mlflow_conn_settings.EXPERIMENT_NAME)
        mlflow.set_experiment_tag("project", "PenAI MCP")
        logger.info("MLflow tracing on | %s | experiment=%s", mlflow_conn_settings.TRACKING_URL, mlflow_conn_settings.EXPERIMENT_NAME)
    except (MlflowException, OSError) as error:
        mlflow.tracing.disable()
        logger.warning("Could not connect to MLflow at %s, tracing is off: %s", mlflow_conn_settings.TRACKING_URL, str(error)[:200])
