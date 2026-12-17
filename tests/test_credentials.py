from answershare import credentials


def test_env_var_wins(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "placeholder")
    assert credentials.gemini_key() == "placeholder"


def test_missing_key_is_none(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setattr(credentials, "_windows_generic_credential", lambda target: None)
    assert credentials.gemini_key() is None
