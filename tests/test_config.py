from pathlib import Path

from seedance_style_remake.config import DEFAULT_MODEL, load_config


def test_config_loads_dotenv_and_env_has_priority(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SEEDANCE_STYLE_HOME", str(tmp_path / "missing-home"))
    (tmp_path / ".env").write_text(
        "\n".join(
            [
                "ARK_API_KEY=from_file",
                "SEEDANCE_STYLE_MODEL=file_model",
                "TOS_BUCKET=file_bucket",
                "TOS_REGION=cn-shanghai",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("ARK_API_KEY", "from_shell")

    config = load_config()

    assert config.api_key == "from_shell"
    assert config.model == "file_model"
    assert config.tos_bucket == "file_bucket"
    assert config.tos_region == "cn-shanghai"


def test_config_allows_local_commands_without_api_key(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SEEDANCE_STYLE_HOME", str(tmp_path / "missing-home"))
    monkeypatch.delenv("ARK_API_KEY", raising=False)
    monkeypatch.delenv("SEEDANCE_STYLE_MODEL", raising=False)
    monkeypatch.delenv("TOS_BUCKET", raising=False)
    monkeypatch.delenv("TOS_REGION", raising=False)

    config = load_config()

    assert config.api_key == ""
    assert config.model == DEFAULT_MODEL


def test_config_accepts_seedance_model_aliases(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SEEDANCE_STYLE_HOME", str(tmp_path / "missing-home"))
    monkeypatch.delenv("SEEDANCE_STYLE_MODEL", raising=False)
    monkeypatch.setenv("SEEDANCE_MODEL", "ep-model")
    monkeypatch.setenv("SEEDANCE_ENDPOINT", "ep-endpoint")

    config = load_config()

    assert config.model == "ep-model"


def test_config_accepts_seedance_endpoint_alias(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SEEDANCE_STYLE_HOME", str(tmp_path / "missing-home"))
    monkeypatch.delenv("SEEDANCE_STYLE_MODEL", raising=False)
    monkeypatch.delenv("SEEDANCE_MODEL", raising=False)
    monkeypatch.setenv("SEEDANCE_ENDPOINT", "ep-endpoint")

    config = load_config()

    assert config.model == "ep-endpoint"
