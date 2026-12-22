import pytest

from run_claude.config import load_secrets


def test_load_secrets_resolves_file_reference(tmp_path, monkeypatch):
    key_file = tmp_path / "strata-api-key"
    key_file.write_text("abc123secret\n", encoding="utf-8")
    (tmp_path / ".secrets").write_text(
        f'STRATA_API_KEY: "file:{key_file}"\nPLAIN_KEY: "plain-value"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("RUN_CLAUDE_HOME", str(tmp_path))

    cfg = load_secrets()

    assert cfg["STRATA_API_KEY"] == "abc123secret"
    assert cfg["PLAIN_KEY"] == "plain-value"


def test_load_secrets_missing_file_reference_omits_key(tmp_path, monkeypatch, capsys):
    (tmp_path / ".secrets").write_text(
        'STRATA_API_KEY: "file:' + str(tmp_path / "missing") + '"\nPLAIN_KEY: "plain"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("RUN_CLAUDE_HOME", str(tmp_path))

    cfg = load_secrets()

    assert cfg.get("STRATA_API_KEY") is None
    assert cfg["PLAIN_KEY"] == "plain"
    assert "unreadable" in capsys.readouterr().err
