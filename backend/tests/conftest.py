import pytest


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "simulated")
    monkeypatch.setenv("SUBMISSION_MODE", "false")
    monkeypatch.setenv("SENTRY_DSN", "")
    monkeypatch.setenv("SIMULATED_DELAY_SECONDS", "0")
    monkeypatch.setenv("TOOL_DELAY_SECONDS", "0")
