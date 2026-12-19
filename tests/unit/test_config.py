from pathlib import Path

import pytest

from apiframework.config.settings import RunSettings, interpolate, load_environment
from apiframework.core.errors import ConfigError
from tests.unit.conftest import make_config


def _write(tmp_path: Path, name: str, text: str) -> Path:
    (tmp_path / f"{name}.yaml").write_text(text, encoding="utf-8")
    return tmp_path


def test_interpolate_uses_env_value_then_default() -> None:
    env = {"HOST": "api.test"}
    assert interpolate("https://${HOST}/v1", env) == "https://api.test/v1"
    assert interpolate("${MISSING:-fallback}", env) == "fallback"
    assert interpolate({"a": ["${HOST}", 3]}, env) == {"a": ["api.test", 3]}


def test_interpolate_missing_required_var_names_the_variable() -> None:
    with pytest.raises(ConfigError, match="SECRET_TOKEN"):
        interpolate("${SECRET_TOKEN}", {})


def test_load_environment_builds_services(tmp_path: Path) -> None:
    cfg_dir = _write(
        tmp_path,
        "qa",
        """
services:
  users:
    base_url: "${USERS_URL:-http://users.test}"
    auth: {type: bearer, token: "${TOKEN:-abc}"}
    roles:
      admin: {type: basic, username: a, password: b}
""",
    )
    env = load_environment("qa", cfg_dir, environ={})
    users = env.service("users")
    assert users.base_url == "http://users.test"
    assert users.auth.type == "bearer"
    assert users.auth.params == {"token": "abc"}
    assert users.auth_for("admin").type == "basic"
    assert users.auth_for("anonymous").type == "none"
    assert users.auth_for(None) is users.auth


def test_unknown_env_lists_available_envs(tmp_path: Path) -> None:
    _write(tmp_path, "dev", "services: {a: {base_url: 'http://a'}}")
    with pytest.raises(ConfigError, match="Available: dev"):
        load_environment("prod", tmp_path)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("services: {}", "at least one service"),
        ("services: {a: {base_url: 'http://a', timeout_s: -1}}", "Invalid service config"),
        ("services: {a: {base_url: 'http://a', unknown_key: 1}}", "Invalid service config"),
    ],
)
def test_invalid_config_is_rejected(tmp_path: Path, text: str, message: str) -> None:
    _write(tmp_path, "bad", text)
    with pytest.raises(ConfigError, match=message):
        load_environment("bad", tmp_path)


def test_unknown_service_and_role_errors_list_known_names(tmp_path: Path) -> None:
    _write(tmp_path, "e", "services: {a: {base_url: 'http://a'}}")
    env = load_environment("e", tmp_path)
    with pytest.raises(ConfigError, match="Known: a"):
        env.service("b")
    with pytest.raises(ConfigError, match="no role 'admin'"):
        make_config().auth_for("admin")


def test_run_settings_read_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENV", "staging")
    monkeypatch.setenv("FAKER_SEED", "42")
    settings = RunSettings(_env_file=None)  # type: ignore[call-arg]
    assert settings.env == "staging"
    assert settings.faker_seed == 42
