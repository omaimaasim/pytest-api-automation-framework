"""Configuration layer.

Two sources, with a clear precedence:

1. ``config/environments/<env>.yaml`` describes the services of one environment
   (base URL, timeouts, auth, SLAs). Values may reference environment variables
   with ``${VAR}`` or ``${VAR:-default}``, so secrets never live in the file.
2. Environment variables / ``.env`` (via pydantic-settings) hold run-level
   settings and secrets. Env vars always win over ``.env``.
"""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from apiframework.core.errors import ConfigError

_ENV_REF = re.compile(r"\$\{(?P<name>[A-Za-z_][A-Za-z0-9_]*)(?::-(?P<default>[^}]*))?\}")


class RunSettings(BaseSettings):
    """Run-level settings read from env vars and the optional ``.env`` file."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: str = Field(default="local", description="Environment file to load.")
    log_level: str = "INFO"
    faker_seed: int | None = None
    run_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:8])
    config_dir: Path = Path("config/environments")


class AuthConfig(BaseModel):
    """Auth settings for one service/role. ``type`` selects the strategy; the
    remaining keys are strategy-specific parameters."""

    model_config = ConfigDict(extra="allow")

    type: str = "none"

    @property
    def params(self) -> dict[str, Any]:
        return dict(self.model_extra or {})


class ServiceConfig(BaseModel):
    """Everything the framework needs to talk to one service."""

    model_config = ConfigDict(extra="forbid")

    name: str
    base_url: str
    protocol: str = "rest"
    timeout_s: float = Field(default=10.0, gt=0)
    verify_ssl: bool = True
    health_path: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    response_time_sla_ms: int = Field(default=2000, gt=0)
    max_retries: int = Field(default=2, ge=0, le=5)
    backoff_s: float = Field(default=0.5, ge=0)
    max_retry_after_s: float = Field(default=10.0, ge=0)
    # Politeness throttle: minimum seconds between two requests from one client
    # (per process). Use it for shared or public APIs with rate limits.
    min_interval_s: float = Field(default=0.0, ge=0, le=60)
    client_cert: str | None = None
    client_key: str | None = None
    auth: AuthConfig = Field(default_factory=AuthConfig)
    roles: dict[str, AuthConfig] = Field(default_factory=dict)

    def auth_for(self, role: str | None) -> AuthConfig:
        """Auth config for a role; ``None``/``"default"`` returns the service default,
        ``"anonymous"`` always returns no auth."""
        if role in (None, "default"):
            return self.auth
        if role == "anonymous":
            return AuthConfig(type="none")
        try:
            return self.roles[role]
        except KeyError:
            known = ", ".join(sorted(self.roles)) or "none"
            raise ConfigError(
                f"Service '{self.name}' has no role '{role}'. Known roles: {known}"
            ) from None


class EnvironmentConfig(BaseModel):
    name: str
    services: dict[str, ServiceConfig]

    def service(self, name: str) -> ServiceConfig:
        try:
            return self.services[name]
        except KeyError:
            known = ", ".join(sorted(self.services))
            raise ConfigError(
                f"Service '{name}' is not defined in env '{self.name}'. Known: {known}"
            ) from None


def interpolate(value: Any, environ: Mapping[str, str] | None = None) -> Any:
    """Recursively replace ``${VAR}`` / ``${VAR:-default}`` in strings."""
    env = os.environ if environ is None else environ

    def _replace(match: re.Match[str]) -> str:
        name, default = match.group("name"), match.group("default")
        if name in env:
            return env[name]
        if default is not None:
            return default
        raise ConfigError(
            f"Environment variable '{name}' is required by the config but is not set. "
            "Add it to your .env file (see .env.example) or to CI secrets."
        )

    if isinstance(value, str):
        return _ENV_REF.sub(_replace, value)
    if isinstance(value, dict):
        return {k: interpolate(v, env) for k, v in value.items()}
    if isinstance(value, list):
        return [interpolate(v, env) for v in value]
    return value


def service_names(env: str, config_dir: Path) -> set[str] | None:
    """Service names defined for ``env`` without resolving variables (``None`` if the
    file is missing or unreadable). Used to select which test suites can run."""
    path = config_dir / f"{env}.yaml"
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return None
    services = raw.get("services") if isinstance(raw, dict) else None
    return set(services) if isinstance(services, dict) else None


def load_environment(
    env: str, config_dir: Path, environ: Mapping[str, str] | None = None
) -> EnvironmentConfig:
    """Load and validate ``<config_dir>/<env>.yaml``."""
    path = config_dir / f"{env}.yaml"
    if not path.is_file():
        available = ", ".join(sorted(p.stem for p in config_dir.glob("*.yaml"))) or "none"
        raise ConfigError(f"No config for env '{env}' at {path}. Available: {available}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    services_raw = raw.get("services")
    if not isinstance(services_raw, dict) or not services_raw:
        raise ConfigError(f"{path} must define at least one service under 'services:'")
    try:
        services = {
            name: ServiceConfig(name=name, **interpolate(cfg, environ))
            for name, cfg in services_raw.items()
        }
    except ValidationError as exc:
        raise ConfigError(f"Invalid service config in {path}:\n{exc}") from exc
    return EnvironmentConfig(name=env, services=services)
