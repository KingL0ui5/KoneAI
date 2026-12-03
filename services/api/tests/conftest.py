import pytest

from app import config


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    """Each test gets its own data dir and placeholder keys, whatever is in the local .env."""
    for k, v in {"DATA_DIR": str(tmp_path), "LLM_API_KEY": "placeholder", "KEENABLE_API_KEY": "keen_placeholder", "CREEM_API_KEY": "creem_test_placeholder", "CREEM_WEBHOOK_SECRET": "whsec_placeholder"}.items():
        monkeypatch.setenv(k, v)
    config.settings.cache_clear()
    yield
    config.settings.cache_clear()
