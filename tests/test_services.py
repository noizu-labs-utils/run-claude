"""Tests for run_claude.services (requires_service metadata) and profile wiring.

All tests are hermetic: subprocess/socket/secret paths are mocked or pointed
at tmp_path. No test spawns a real process or touches the real
~/.config/run-claude/.secrets.
"""

# purpose: unit tests for run_claude.services (requires_service) + profile wiring
# owns: nothing — exercises services.py + profiles.py hermetically (no real
#       processes, sockets, or secrets files)
# works-with: monkeypatched seams (service_ready/spawn_service/read_pid/
#       resolve_secret/secrets_file/SERVICE_STATE_DIR)
# invariants: never spawns a real process; never touches ~/.config secrets
# refreshed: 2026-12-22

import os
import stat
from types import SimpleNamespace

import pytest

from run_claude import services
from run_claude.services import (
    ServiceSpec,
    collect_service_specs,
    ensure_service,
    ensure_services,
    expand_value,
    persist_secret,
    read_pid,
    resolve_secret,
    services_status,
    spec_from_metadata,
)


# --- helpers ---------------------------------------------------------------

def _model(name="jimmy/llama3.1-8b", svc=None):
    """ModelDef stand-in: only .model_name and .metadata.requires_service."""
    return SimpleNamespace(model_name=name, metadata=SimpleNamespace(requires_service=svc))


def _jimmy_block():
    return {
        "name": "jimmy",
        "cwd": str(_CWD_DIR),  # patched per-test below; replaced by tmp_path users
        "cmd": ["npm", "run", "serve:interop"],
        "env": {"JIMMY_MW_PORT": "8788"},
        "secrets": ["JIMMY_MW_TOKEN"],
        "ready": {"tcp": "127.0.0.1:8788"},
        "timeout_s": 2,
    }


_CWD_DIR = "/nonexistent-by-default"


@pytest.fixture(autouse=True)
def _hermetic(tmp_path, monkeypatch):
    """Point all service runtime state at tmp_path; no real secrets, no real sockets."""
    monkeypatch.setattr(services, "SERVICE_STATE_DIR", tmp_path / "services")
    monkeypatch.setattr(services, "secrets_file", lambda: tmp_path / ".secrets")
    monkeypatch.setattr(services, "read_persisted_secret", lambda var: None)


# --- expand_value ----------------------------------------------------------

class TestExpandValue:
    def test_expands_set_var(self, monkeypatch):
        monkeypatch.setenv("SVC_TEST_VAR", "hello")
        assert expand_value("x${SVC_TEST_VAR}y") == "xhelloy"

    def test_default_when_unset(self, monkeypatch):
        monkeypatch.delenv("SVC_TEST_VAR", raising=False)
        assert expand_value("${SVC_TEST_VAR:-fallback}") == "fallback"

    def test_empty_when_unset_no_default(self, monkeypatch):
        monkeypatch.delenv("SVC_TEST_VAR", raising=False)
        assert expand_value("a${SVC_TEST_VAR}b") == "ab"

    def test_set_var_wins_over_default(self, monkeypatch):
        monkeypatch.setenv("SVC_TEST_VAR", "real")
        assert expand_value("${SVC_TEST_VAR:-fallback}") == "real"

    def test_tilde_expansion(self, monkeypatch):
        monkeypatch.setenv("HOME", "/tmp/fakehome")
        assert expand_value("~") == "/tmp/fakehome"
        assert expand_value("~/sub/dir") == "/tmp/fakehome/sub/dir"

    def test_tilde_after_default_expansion(self, monkeypatch):
        monkeypatch.delenv("SVC_TEST_VAR", raising=False)
        monkeypatch.setenv("HOME", "/tmp/fakehome")
        assert expand_value("${SVC_TEST_VAR:-~}/proj") == "/tmp/fakehome/proj"


# --- spec collection -------------------------------------------------------

class TestCollectServiceSpecs:
    def test_collects_from_metadata(self):
        m = _model(svc={"name": "svc-a", "cmd": ["x"], "ready": {"tcp": "127.0.0.1:1"}})
        specs = collect_service_specs([m])
        assert set(specs) == {"svc-a"}
        assert specs["svc-a"].cmd == ["x"]

    def test_first_definition_wins_on_duplicate_name(self):
        m1 = _model(svc={"name": "svc-a", "cmd": ["first"]})
        m2 = _model(name="other", svc={"name": "svc-a", "cmd": ["second"]})
        specs = collect_service_specs([m1, m2])
        assert specs["svc-a"].cmd == ["first"]

    def test_skips_models_without_requires_service(self):
        assert collect_service_specs([_model(svc=None), _model(svc={})]) == {}

    def test_spec_from_metadata_defaults(self):
        spec = spec_from_metadata("fallback-name", {"cmd": ["run"]})
        assert spec.name == "fallback-name"
        assert spec.timeout_s == services.DEFAULT_TIMEOUT_S
        assert spec.ready_tcp == "" and spec.ready_http == ""

    def test_spec_from_metadata_rejects_non_dict(self):
        assert spec_from_metadata("x", "nope") is None


# --- ensure_service --------------------------------------------------------

class TestEnsureService:
    def test_already_ready_skips_spawn(self, monkeypatch):
        spec = ServiceSpec(name="svc", cmd=["x"], ready_tcp="127.0.0.1:1")
        monkeypatch.setattr(services, "service_ready", lambda s: True)
        spawned = []
        monkeypatch.setattr(services, "spawn_service", lambda *a, **k: spawned.append(a))
        status, detail = ensure_service(spec)
        assert status == "ready"
        assert spawned == []

    def test_spawns_and_reports_started(self, monkeypatch):
        spec = ServiceSpec(name="svc", cmd=["x"], ready_tcp="127.0.0.1:1", env={"PORT": "9"})
        monkeypatch.setattr(services, "service_ready", lambda s: False)
        monkeypatch.setattr(services, "read_pid", lambda s: None)
        def _fake_resolve(var, debug=False):
            os.environ[var] = "fake-tok"
            return "fake-tok"

        monkeypatch.setattr(services, "resolve_secret", _fake_resolve)
        seen = {}
        monkeypatch.setattr(
            services, "spawn_service",
            lambda s, env, debug=False: seen.update(dict(env)) or 4242,
        )
        monkeypatch.setattr(services, "wait_until_ready", lambda s: True)
        status, detail = ensure_service(spec)
        assert status == "started"
        assert seen["PORT"] == "9"
        assert "JIMMY_MW_TOKEN" not in seen or seen["JIMMY_MW_TOKEN"] == "fake-tok"

    def test_timeout_warns_and_does_not_raise(self, monkeypatch):
        spec = ServiceSpec(name="svc", cmd=["x"], ready_tcp="127.0.0.1:1")
        monkeypatch.setattr(services, "service_ready", lambda s: False)
        monkeypatch.setattr(services, "read_pid", lambda s: None)
        monkeypatch.setattr(services, "spawn_service", lambda s, env, debug=False: 4242)
        monkeypatch.setattr(services, "wait_until_ready", lambda s: False)
        status, detail = ensure_service(spec)
        assert status == "warning"
        assert "did not become ready" in detail

    def test_ensure_services_never_raises_on_warning(self, monkeypatch, capsys):
        spec_model = _model(svc={"name": "svc", "cmd": ["x"], "ready": {"tcp": "127.0.0.1:1"}})
        monkeypatch.setattr(services, "service_ready", lambda s: False)
        monkeypatch.setattr(services, "read_pid", lambda s: None)
        monkeypatch.setattr(services, "spawn_service", lambda s, env, debug=False: 4242)
        monkeypatch.setattr(services, "wait_until_ready", lambda s: False)
        results = ensure_services([spec_model])
        assert len(results) == 1 and results[0][0] == "warning"
        err = capsys.readouterr().err
        assert "Warning:" in err  # one clear warning, enter continues

    def test_alive_pid_not_ready_waits_no_second_spawn(self, monkeypatch):
        spec = ServiceSpec(name="svc", cmd=["x"], ready_tcp="127.0.0.1:1")
        monkeypatch.setattr(services, "service_ready", lambda s: False)
        monkeypatch.setattr(services, "read_pid", lambda s: 1234)
        monkeypatch.setattr(services, "pid_alive", lambda pid: True)
        spawned = []
        monkeypatch.setattr(services, "spawn_service", lambda *a, **k: spawned.append(1))
        monkeypatch.setattr(services, "wait_until_ready", lambda s: True)
        status, detail = ensure_service(spec)
        assert status == "started"  # existing process became ready
        assert spawned == []  # never spawned a second copy

    def test_alive_pid_timeout_warns_without_spawn(self, monkeypatch):
        spec = ServiceSpec(name="svc", cmd=["x"], ready_tcp="127.0.0.1:1")
        monkeypatch.setattr(services, "service_ready", lambda s: False)
        monkeypatch.setattr(services, "read_pid", lambda s: 1234)
        monkeypatch.setattr(services, "pid_alive", lambda pid: True)
        spawned = []
        monkeypatch.setattr(services, "spawn_service", lambda *a, **k: spawned.append(1))
        monkeypatch.setattr(services, "wait_until_ready", lambda s: False)
        status, detail = ensure_service(spec)
        assert status == "warning"
        assert "alive but not ready" in detail
        assert spawned == []

    def test_missing_cwd_warns_and_skips(self, monkeypatch):
        spec = ServiceSpec(name="svc", cmd=["x"], cwd="/definitely/not/a/dir", ready_tcp="127.0.0.1:1")
        monkeypatch.setattr(services, "service_ready", lambda s: False)
        monkeypatch.setattr(services, "read_pid", lambda s: None)
        spawned = []
        monkeypatch.setattr(services, "spawn_service", lambda *a, **k: spawned.append(1))
        status, detail = ensure_service(spec)
        assert status == "warning"
        assert "cwd" in detail
        assert spawned == []

    def test_no_cmd_warns(self, monkeypatch):
        spec = ServiceSpec(name="svc", ready_tcp="127.0.0.1:1")
        monkeypatch.setattr(services, "service_ready", lambda s: False)
        monkeypatch.setattr(services, "read_pid", lambda s: None)
        status, detail = ensure_service(spec)
        assert status == "warning"
        assert "no cmd" in detail

    def test_unresolvable_secret_warns_and_skips(self, monkeypatch):
        spec = ServiceSpec(name="svc", cmd=["x"], secrets=["MISSING_VAR"], ready_tcp="127.0.0.1:1")
        monkeypatch.setattr(services, "resolve_secret", lambda var, debug=False: None)
        spawned = []
        monkeypatch.setattr(services, "spawn_service", lambda *a, **k: spawned.append(1))
        status, detail = ensure_service(spec)
        assert status == "warning"
        assert "MISSING_VAR" in detail
        assert spawned == []

    def test_distinct_services_dedup(self, monkeypatch):
        m1 = _model(svc={"name": "svc", "cmd": ["x"], "ready": {"tcp": "127.0.0.1:1"}})
        m2 = _model(name="other", svc={"name": "svc", "cmd": ["x"], "ready": {"tcp": "127.0.0.1:1"}})
        monkeypatch.setattr(services, "service_ready", lambda s: True)
        results = ensure_services([m1, m2])
        assert len(results) == 1


# --- services_status (report-only) -----------------------------------------

class TestServicesStatus:
    def test_reports_not_running_without_spawning(self, monkeypatch):
        spec_model = _model(svc={"name": "svc", "cmd": ["x"], "ready": {"tcp": "127.0.0.1:1"}})
        monkeypatch.setattr(services, "service_ready", lambda s: False)
        monkeypatch.setattr(services, "read_pid", lambda s: None)
        monkeypatch.setattr(
            services, "spawn_service",
            lambda *a, **k: (_ for _ in ()).throw(AssertionError("status must not spawn")),
        )
        out = services_status([spec_model])
        assert out == [("svc", "not running")]

    def test_reports_ready_and_alive_not_ready(self, monkeypatch):
        m = _model(svc={"name": "svc", "cmd": ["x"], "ready": {"tcp": "127.0.0.1:1"}})
        monkeypatch.setattr(services, "service_ready", lambda s: True)
        assert services_status([m]) == [("svc", "ready")]
        monkeypatch.setattr(services, "service_ready", lambda s: False)
        monkeypatch.setattr(services, "read_pid", lambda s: 77)
        monkeypatch.setattr(services, "pid_alive", lambda pid: True)
        name, state = services_status([m])[0]
        assert name == "svc" and "not ready" in state

    def test_empty_when_no_services(self):
        assert services_status([_model(svc=None)]) == []


# --- pid bookkeeping ---------------------------------------------------------

class TestPidBookkeeping:
    def test_read_pid_missing_or_garbage(self, tmp_path):
        spec = ServiceSpec(name="p")
        assert read_pid(spec) is None  # pid file absent
        services.SERVICE_STATE_DIR.mkdir(parents=True, exist_ok=True)
        services.SERVICE_STATE_DIR.joinpath("p.pid").write_text("not-a-pid")
        assert read_pid(spec) is None
        services.SERVICE_STATE_DIR.joinpath("p.pid").write_text("4321")
        assert read_pid(spec) == 4321

    def test_pid_alive_rejects_absent_pid(self):
        # os.kill raises OSError for a pid no process owns -> pid_alive False
        assert services.pid_alive(10**12) is False


# --- secrets -----------------------------------------------------------------

class TestSecrets:
    def test_persist_appends_and_never_clobbers(self, tmp_path):
        assert persist_secret("TOK_VAR", "v1") is True
        assert persist_secret("OTHER_VAR", "w") is True
        assert persist_secret("TOK_VAR", "v2-ignored") is True  # already there
        text = (tmp_path / ".secrets").read_text()
        assert 'TOK_VAR: "v1"' in text and 'OTHER_VAR: "w"' in text
        assert "v2-ignored" not in text
        mode = stat.S_IMODE((tmp_path / ".secrets").stat().st_mode)
        assert mode & 0o077 == 0  # owner-only

    def test_resolve_prefers_env(self, monkeypatch):
        monkeypatch.setenv("TOK_VAR", "from-env")
        assert resolve_secret("TOK_VAR") == "from-env"

    def test_resolve_generates_and_persists(self, monkeypatch):
        monkeypatch.delenv("TOK_VAR", raising=False)
        val = resolve_secret("TOK_VAR")
        assert val and len(val) >= 32  # token_urlsafe(32)
        assert os.environ["TOK_VAR"] == val
        assert f'TOK_VAR: "{val}"' in (services.secrets_file()).read_text()
        # second resolve returns the persisted value, not a new one
        monkeypatch.setattr(services, "read_persisted_secret", lambda var: val)
        monkeypatch.delenv("TOK_VAR", raising=False)
        assert resolve_secret("TOK_VAR") == val


# --- profile wiring (extended_extra + jimmy placement) -----------------------

@pytest.fixture
def _hermetic_profile_loader(tmp_path, monkeypatch):
    """Pin profile/model resolution to the built-in catalog in this repo."""
    monkeypatch.setattr("run_claude.profiles.get_user_models_file", lambda: tmp_path / "no-user-models.yaml")
    monkeypatch.setattr("run_claude.profiles.get_user_profiles_file", lambda: tmp_path / "no-user-profiles.yaml")
    monkeypatch.setattr("run_claude.profiles.get_user_profiles_override_file", lambda: tmp_path / "no-user-profile-override.yaml")
    from run_claude.profiles import clear_caches
    clear_caches()
    yield
    clear_caches()


class TestProfileWiring:
    def test_local_excludes_jimmy_and_injected_extras_free_only(self, _hermetic_profile_loader):
        """2026-12-25: local is a free-only lane — exclude_models drops the
        resolver-injected extras (ultra/fast/cheap) and jimmy; anthropic keeps
        jimmy out as before."""
        from run_claude.profiles import load_profile

        local = load_profile("local")
        assert local is not None
        local_names = [m.model_name for m in local.model_list]
        for excluded in ("ultra", "fast", "cheap", "jimmy/llama3.1-8b"):
            assert excluded not in local_names, f"{excluded} should be excluded from local"

        anth = load_profile("anthropic")
        assert anth is not None
        anth_names = [m.model_name for m in anth.model_list]
        assert "jimmy/llama3.1-8b" not in anth_names

    def test_local_haiku_unchanged(self, _hermetic_profile_loader):
        from run_claude.profiles import load_profile

        local = load_profile("local")
        assert local.meta.haiku_model == "zeno/socrates-1"

    def test_jimmy_def_carries_requires_service_and_to_dict_drops_it(self, _hermetic_profile_loader):
        """Jimmy is excluded from the free-only local model_list, but its catalog
        definition still carries the requires_service block for any profile that
        re-enables it."""
        from run_claude.profiles import load_model_definitions

        models = load_model_definitions(force_reload=True, quiet=True)
        jimmy = models["jimmy/llama3.1-8b"]
        block = jimmy.metadata.requires_service
        assert block and block["name"] == "jimmy"
        assert block["ready"]["tcp"] == "127.0.0.1:8788"
        assert "serve:interop" in block["cmd"]
        # W17: wrapper's system-prompt replace mode is opted in via service env
        env = block["env"]
        assert env["JIMMY_MW_SYSTEM_MODE"] == "replace"
        assert env["JIMMY_MW_PORT"] == "8788"
        # metadata (incl. requires_service) must not leak into the litellm payload
        d = jimmy.to_dict()
        assert "requires_service" not in str(d)
        assert jimmy.litellm_params["api_base"] == "http://127.0.0.1:8788/v1"
        assert jimmy.litellm_params["api_key"] == "os.environ/JIMMY_MW_TOKEN"
