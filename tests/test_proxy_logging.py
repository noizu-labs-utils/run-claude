"""Tests for proxy log path selection and optional HTTP client logging."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from unittest.mock import Mock

import pytest

from run_claude import proxy


def test_get_log_file_respects_explicit_env(monkeypatch, tmp_path):
    configured = tmp_path / "custom-litellm.log"
    monkeypatch.setenv("LITELLM_LOG_FILE", str(configured))

    assert proxy.get_log_file() == configured


def test_get_log_file_prefers_state_dir(monkeypatch, tmp_path):
    monkeypatch.delenv("LITELLM_LOG_FILE", raising=False)
    monkeypatch.setattr(proxy, "get_state_dir", lambda: tmp_path)

    assert proxy.get_log_file() == tmp_path / "proxy.log"


def test_get_log_file_falls_back_to_var_log_when_state_unwritable(monkeypatch, tmp_path):
    monkeypatch.delenv("LITELLM_LOG_FILE", raising=False)
    monkeypatch.setattr(proxy, "get_state_dir", lambda: tmp_path)

    def fake_can_write(path: Path) -> bool:
        return str(path).startswith("/var/log/")

    monkeypatch.setattr(proxy, "_can_write_log_file", fake_can_write)

    assert proxy.get_log_file() == Path("/var/log/litellm-proxy.log")


def test_httpx_logging_setup_is_nonfatal_when_no_log_file_is_writable(monkeypatch, tmp_path):
    monkeypatch.delenv("RUN_CLAUDE_HTTPX_LOG_FILE", raising=False)
    monkeypatch.setattr(proxy, "get_state_dir", lambda: tmp_path)

    def fail_file_handler(*_args, **_kwargs):
        raise PermissionError("not writable")

    monkeypatch.setattr(logging, "FileHandler", fail_file_handler)

    proxy._setup_httpx_logging()


def test_pid_permission_error_means_process_exists(monkeypatch, tmp_path):
    pid_file = tmp_path / "front-proxy.pid"
    pid_file.write_text("12345", encoding="utf-8")
    monkeypatch.setattr(proxy, "get_front_proxy_pid_file", lambda: pid_file)

    def deny_signal(_pid: int, _signal: int) -> None:
        raise PermissionError("permission limited")

    monkeypatch.setattr(proxy.os, "kill", deny_signal)

    assert proxy.is_front_proxy_running() is True
    assert pid_file.exists()


def test_stale_front_proxy_pid_is_nonfatal_when_pid_file_is_read_only(
    monkeypatch, tmp_path
):
    pid_file = tmp_path / "front-proxy.pid"
    pid_file.write_text("12345", encoding="utf-8")
    monkeypatch.setattr(proxy, "get_front_proxy_pid_file", lambda: pid_file)
    monkeypatch.setattr(proxy.os, "kill", Mock(side_effect=ProcessLookupError))
    monkeypatch.setattr(
        Path, "unlink", Mock(side_effect=OSError("read-only filesystem"))
    )

    assert proxy.is_front_proxy_running() is False


def test_redact_url_credentials_keeps_host_and_user():
    redacted = proxy._redact_url_credentials(
        "postgresql://postgres:secret-password@localhost:5433/postgres?sslmode=disable"
    )

    assert redacted == "postgresql://postgres:<redacted>@localhost:5433/postgres?sslmode=disable"
    assert "secret-password" not in redacted


# --- secret-leak redaction (2026-12-25): model dumps + error echoes ---

FAKE_MODEL_KEY = "sk-fake-STRATA-0123456789abcdef"
FAKE_MASTER_KEY = "sk-fake-MASTER-key-00000000"


def _fake_model_def():
    return {
        "model_name": "test/fake-model",
        "litellm_params": {
            "model": "openai/fake-model",
            "api_base": "http://127.0.0.1:9999/v1",
            "api_key": FAKE_MODEL_KEY,
        },
    }


def test_models_yaml_list_redacts_api_key(capsys):
    proxy._log_model_defs_yaml([_fake_model_def()])
    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert "[MODELS_YAML_LIST]" in output
    assert "<redacted>" in output
    assert FAKE_MODEL_KEY not in output


def test_collect_secret_values_and_scrub():
    values = proxy._collect_secret_values(_fake_model_def())
    assert values == [FAKE_MODEL_KEY]
    text = f"boom near {FAKE_MODEL_KEY} (trailing)"
    scrubbed = proxy._scrub_secrets(text, values)
    assert FAKE_MODEL_KEY not in scrubbed and "<redacted>" in scrubbed
    # Short strings under sensitive keys are never collected (no false hits).
    assert proxy._collect_secret_values({"api_key": "short"}) == []


def test_add_model_failure_does_not_echo_api_key(monkeypatch, capsys):
    echo = f'{{"error": "LiteLLM rejected: invalid litellm_params {FAKE_MODEL_KEY}"}}'
    resp = Mock(status_code=400, text=echo)
    resp.json.side_effect = ValueError("not json")
    monkeypatch.setattr(proxy, "httpx", Mock(post=Mock(return_value=resp)))
    monkeypatch.setattr(proxy, "get_proxy_url", lambda: "http://127.0.0.1:4444")
    monkeypatch.setattr(proxy, "get_master_key", lambda: FAKE_MASTER_KEY)

    assert proxy.add_model(_fake_model_def(), debug=True) is False

    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert FAKE_MODEL_KEY not in output
    assert FAKE_MASTER_KEY not in output
    assert "<redacted>" in output


# --- known-value scrub (2026-12-25 review): key-name redaction alone misses
# --- secrets echoed under non-sensitive keys, in message text or in URLs.

HEX_KEY = "a1b2c3d4e5f60718293a4b5c6d7e8f90"  # 32 hex chars, deliberately not sk-


def test_env_secret_values_collects_key_named_vars(monkeypatch):
    monkeypatch.setenv("RC_TEST_API_KEY", HEX_KEY)
    monkeypatch.setenv("RC_TEST_SHORT_KEY", "short")   # <16 chars: never collected
    monkeypatch.setenv("RC_TEST_PLAINVAR", HEX_KEY)    # no KEY/TOKEN/... marker: skipped
    monkeypatch.setenv("RC_MONKEY_BUSINESS", HEX_KEY)  # KEY must be a whole word: skipped
    values = proxy._env_secret_values()
    assert HEX_KEY in values
    assert "short" not in values
    assert values.count(HEX_KEY) == 1


def test_master_key_from_config_file_only_is_scrubbed(monkeypatch):
    CONFIG_ONLY_KEY = "f00ba4c0ffee1234567890abcdef4242"
    monkeypatch.delenv("LITELLM_MASTER_KEY", raising=False)
    monkeypatch.setattr(proxy, "get_master_key", lambda: CONFIG_ONLY_KEY)  # config file only
    monkeypatch.setattr(proxy, "_KNOWN_SECRET_VALUES", set())
    resp = Mock(status_code=500, text=f'{{"error": "boom {CONFIG_ONLY_KEY}"}}')
    monkeypatch.setattr(proxy, "_admin_request", lambda *a, **k: resp)

    with pytest.raises(RuntimeError) as exc:
        proxy.list_named_keys()

    assert CONFIG_ONLY_KEY not in str(exc.value)
    assert "<redacted>" in str(exc.value)


def test_first_model_dump_scrubs_literal_key_under_plain_field_name(monkeypatch, capsys):
    monkeypatch.setattr(proxy, "_KNOWN_SECRET_VALUES", set())
    monkeypatch.setattr(proxy, "get_master_key", lambda: FAKE_MASTER_KEY)
    proxy._log_model_defs_yaml([{"model_name": "test/plain", "note": HEX_KEY}])
    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert HEX_KEY not in output            # registered before the first dump
    assert "<redacted>" in output
    assert "test/plain" in output           # model ids stay readable (no over-redaction)
    assert HEX_KEY in proxy._KNOWN_SECRET_VALUES  # stays registered for later echoes


def test_register_secret_values_reaches_nested_defs(monkeypatch):
    monkeypatch.setattr(proxy, "_KNOWN_SECRET_VALUES", set())
    nested = {"models": [{"litellm_params": {"api_key": HEX_KEY}}]}
    proxy._register_secret_values(nested)
    assert HEX_KEY in proxy._KNOWN_SECRET_VALUES
    scrubbed = proxy._scrub_secrets(f"http://host/v1?token={HEX_KEY}", proxy._echo_scrub_list())
    assert HEX_KEY not in scrubbed and "<redacted>" in scrubbed


def test_add_model_json_failure_scrubs_hex_key_from_message_nested_url(monkeypatch, capsys):
    monkeypatch.setattr(proxy, "_KNOWN_SECRET_VALUES", set())
    monkeypatch.setenv("RC_TEST_API_KEY", HEX_KEY)
    body = json.dumps({
        "error": {"message": f"auth failed for key {HEX_KEY}"},
        "meta": {"detail": {"trace": HEX_KEY}},
        "url": f"http://127.0.0.1:9999/v1?token={HEX_KEY}",
    })
    resp = Mock(status_code=400, text=body)
    resp.json.return_value = json.loads(body)  # parses as JSON: key-redact path alone misses it
    monkeypatch.setattr(proxy, "httpx", Mock(post=Mock(return_value=resp)))
    monkeypatch.setattr(proxy, "get_proxy_url", lambda: "http://127.0.0.1:4444")
    monkeypatch.setattr(proxy, "get_master_key", lambda: FAKE_MASTER_KEY)

    assert proxy.add_model(_fake_model_def(), debug=True) is False

    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert HEX_KEY not in output        # message field, nested field and URL all scrubbed
    assert FAKE_MODEL_KEY not in output
    assert FAKE_MASTER_KEY not in output
    assert "<redacted>" in output
