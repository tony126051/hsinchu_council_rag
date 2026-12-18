import pytest

from council_rag.config import ConfigError, model_settings


def _base(monkeypatch):
    monkeypatch.setenv("COUNCIL_RAG_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("COUNCIL_RAG_MODEL", "test-model")


def test_timeout_default_is_600(monkeypatch):
    _base(monkeypatch)
    monkeypatch.delenv("COUNCIL_RAG_TIMEOUT", raising=False)
    assert model_settings()["timeout"] == 600.0


def test_timeout_env_override(monkeypatch):
    _base(monkeypatch)
    monkeypatch.setenv("COUNCIL_RAG_TIMEOUT", "600")
    assert model_settings()["timeout"] == 600.0


def test_missing_model_config(monkeypatch):
    monkeypatch.delenv("COUNCIL_RAG_BASE_URL", raising=False)
    monkeypatch.delenv("COUNCIL_RAG_MODEL", raising=False)
    with pytest.raises(ConfigError):
        model_settings()
