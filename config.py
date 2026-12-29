# =====================================
# Central Configuration File
# Loads:
# - Secrets from .env
# - Structured config from config.ini
# Provides:
# - penai_conn_settings  (PenAI URL + IngeneroX token)
# - identity_settings    (who the server acts as)
# - app_settings         (config.ini, typed)
# =====================================

import configparser
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

base_dir = Path(__file__).resolve().parent
env_path = base_dir / ".env"

# -------------This part parses the .env file for configurations-------------#
env_file_config = SettingsConfigDict(env_file=str(env_path), env_file_encoding="utf-8", extra="ignore")


# PenAI backend connection
class PenAIConnSettings(BaseSettings):
    model_config = env_file_config

    PENAI_BASE_URL: str
    DOCUMENT_BASE_URL: str = ""
    INGENEROX_BASE_URL: str = ""

    # "http://localhost:9002/" -> "http://localhost:9002"
    @field_validator("PENAI_BASE_URL", "DOCUMENT_BASE_URL", "INGENEROX_BASE_URL")
    @classmethod
    def remove_trailing_slash(cls, value: str) -> str:
        return value.rstrip("/")


# How the MCP server runs: http (deployed, many users) or stdio (Claude Desktop on this PC)
class TransportSettings(BaseSettings):
    model_config = env_file_config

    TRANSPORT: Literal["stdio", "http"] = "http"


# MLflow tracing (same MLflow server as PenAI, separate experiment)
class MLflowConnSettings(BaseSettings):
    model_config = env_file_config

    TRACKING_URL: str = ""
    EXPERIMENT_NAME: str = "PenAI MCP"


# Local (stdio) user. Over http the token and user id come from the request headers instead.
class IdentitySettings(BaseSettings):
    model_config = env_file_config

    # IngeneroX token, forwarded to PenAI as "Authorization: Bearer <token>"
    INGENEROX_AUTH_TOKEN: SecretStr = SecretStr("")
    # PenAI user id, e.g. 204
    PENAI_USER_ID: str = ""


# -----------------.env file parsing ends-------------------#

# -------------This part parses the config.ini file for configurations-------------#
config = configparser.ConfigParser()
config.optionxform = str  # Preserve option key case
ini_path = base_dir / "config.ini"
config.read(ini_path)


def load_ini_as_dict(config: configparser.ConfigParser) -> dict:
    """
    Takes a config object and converts the values into the following dict
    Output : {section_name : {value_name : value}}
    """
    data: dict = {}
    for section in config.sections():
        data.setdefault(section, {})
        for key, value in config[section].items():
            value = value.strip().strip("'\"")
            data[section][key] = value if value != "" else None
    return data


class PenAISettings(BaseModel):
    QUERY_STREAM_ENDPOINT: str
    SUGGESTION_ENDPOINT: str
    PROJECT_ENDPOINT: str
    HEALTH_ENDPOINT: str
    DOCUMENT_ENDPOINT: str
    CONNECT_TIMEOUT: float = Field(gt=0)
    QUERY_READ_TIMEOUT: float = Field(gt=0)
    SHORT_TIMEOUT: float = Field(gt=0)


class MCPSettings(BaseModel):
    SERVER_NAME: str
    # filled from .env (TRANSPORT), not from config.ini
    TRANSPORT: Literal["stdio", "http"] = "http"
    HOST: str = "0.0.0.0"
    PORT: int = Field(default=9005, gt=0)
    STATELESS_HTTP: bool = True


class RuntimeSettings(BaseModel):
    CLARIFICATION_KEY_SEPARATOR: str
    PROJECTS_CACHE_TTL: int = Field(ge=0)
    MAX_PENDING_CLARIFICATIONS: int = Field(gt=0)
    CLARIFICATION_TTL: int = Field(gt=0)
    HEALTH_THRESHOLD: float = Field(ge=0, le=100)
    PLANT_HEALTH_EQUIPMENT_COUNT: int = Field(gt=0)


class MLflowSettings(BaseModel):
    # false = no traces sent (also off when TRACKING_URL is empty in .env)
    ENABLED: bool = True
    # seconds per MLflow request, and retries: keeps startup quick when the MLflow server is down
    REQUEST_TIMEOUT: int = Field(default=5, gt=0)
    MAX_RETRIES: int = Field(default=1, ge=0)


class LoggingSettings(BaseModel):
    LEVEL: str = "INFO"


class AppSettings(BaseSettings):
    # Aggregates all config.ini sections into typed object
    PENAI: PenAISettings
    MCP: MCPSettings
    APP: RuntimeSettings
    MLFLOW: MLflowSettings
    LOGGING: LoggingSettings

    model_config = SettingsConfigDict(extra="ignore")

    @classmethod
    def load_ini(cls):
        return cls(**load_ini_as_dict(config))


# -----------------config.ini file parsing ends-------------------#

penai_conn_settings = PenAIConnSettings()
identity_settings = IdentitySettings()
mlflow_conn_settings = MLflowConnSettings()
app_settings = AppSettings.load_ini()
app_settings.MCP.TRANSPORT = TransportSettings().TRANSPORT


if __name__ == "__main__":
    print("PenAI URL:", penai_conn_settings.PENAI_BASE_URL)
    print("Transport:", app_settings.MCP.TRANSPORT)
