from answershare import credentials


def test_env_var_wins(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "placeholder")
    assert credentials.gemini_key() == "placeholder"


def test_missing_key_is_none(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setattr(credentials, "_windows_generic_credential", lambda target: None)
    assert credentials.gemini_key() is None


def test_an_empty_saved_entry_is_no_key_and_says_so(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setattr(credentials, "_windows_generic_credential", lambda target: "")
    assert credentials.gemini_key() is None
    message = credentials.missing_gemini_key_message()
    assert "it's empty" in message and "Get-Clipboard" in message


def test_no_saved_entry_says_how_to_save_one(monkeypatch):
    monkeypatch.setattr(credentials, "_windows_generic_credential", lambda target: None)
    assert "no Gemini key found" in credentials.missing_gemini_key_message()
