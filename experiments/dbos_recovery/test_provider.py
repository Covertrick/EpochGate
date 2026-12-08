"""Check provider configuration without contacting an API."""

import pytest

from deepseek_model import make_model, usage_limits


def test_missing_key_fails_before_api_contact(monkeypatch):
    for name in ["DEEPSEEK_API_KEY", "DS_API_KEY", "EPOCHGATE_API_KEY"]:
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="Set DEEPSEEK_API_KEY"):
        make_model()


def test_explicit_provider_can_be_constructed_offline(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "offline-test-only-not-a-secret")
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek-chat")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    model = make_model()
    assert model.model_name == "deepseek-chat"
    assert usage_limits().request_limit == 12
