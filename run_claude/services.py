"""
services.py :: Prerequisite services for models — parse `requires_service` metadata,
expand env refs, probe readiness, spawn detached, wait, one-warning-and-continue.
owns: ServiceSpec · collect/ensure/status · ${VAR}/${VAR:-default} + ~ expansion ·
      service-secret resolution (env -> .secrets -> generate+persist, never logged)
works-with: profiles.ModelMetadata (requires_service field) · config.load_secrets /
      get_secrets_file · cli.cmd_enter + agent_runner.cmd_run_agent (hook points)
invariants: warnings NEVER raise or block `enter` — a required-service model is an
      optional extra; never a second copy while the pid file's process is alive;
      secrets only ever land in env/.secrets/log-free paths; loopback services only.
refreshed: coordinator task 2026-12-22 (jimmy auto-start; reusable for strata/lmstudio).

A model entry may declare a `requires_service` block under its `metadata`:

    - model_name: "jimmy/llama3.1-8b"
      litellm_params:
        api_base: http://127.0.0.1:8788/v1
        ...
      metadata:
        requires_service:
          name: jimmy
          cwd: "${RUN_CLAUDE_JIMMY_DIR:-~/Work/Space/Noizu/Projects/chatjimmy-wrapper}"
          cmd: ["npm", "run", "serve:interop"]
          env:
            JIMMY_MW_PORT: "8788"
            JIMMY_MW_TOKEN: "${JIMMY_MW_TOKEN}"
          secrets: [JIMMY_MW_TOKEN]     # env -> ~/.config/run-claude/.secrets -> generate+persist
          ready:
            tcp: "127.0.0.1:8788"       # required readiness probe (host:port)
            # http: "http://127.0.0.1:8788/health"   # optional extra probe
            # http_bearer_env: JIMMY_MW_TOKEN        # optional bearer for the http probe
          timeout_s: 60

Any profile referencing such a model (slot or extended) gets the service checked
and, when necessary, started by `enter` / `with` BEFORE models are registered
with the gateway. Generic by design — no jimmy-specific code lives here.

Failure semantics: a service that cannot be started or readied prints ONE clear
warning and `enter` continues — required_service models are optional extras by
definition, and a missing local service must never brick a session.

Runtime state lives under ~/.local/state/run-claude/services/:
  <name>.log   combined stdout+stderr of the spawned process
  <name>.pid   pid of the spawned process
"""

import os
import re
import secrets as pysecrets
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.request import Request, urlopen

SERVICE_STATE_DIR = Path.home() / ".local" / "state" / "run-claude" / "services"
DEFAULT_TIMEOUT_S = 60
_POLL_INTERVAL_S = 0.5

# ${VAR} or ${VAR:-default}
_VAR_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


@dataclass
class ServiceSpec:
    """One requires_service block resolved from model metadata."""
    name: str
    cwd: str = ""
    cmd: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    ready_tcp: str = ""
    ready_http: str = ""
    ready_http_bearer_env: str = ""
    timeout_s: int = DEFAULT_TIMEOUT_S
    secrets: list[str] = field(default_factory=list)

    @property
    def pid_file(self) -> Path:
        return SERVICE_STATE_DIR / f"{self.name}.pid"

    @property
    def log_file(self) -> Path:
        return SERVICE_STATE_DIR / f"{self.name}.log"


def spec_from_metadata(name: str, block: dict) -> ServiceSpec | None:
    """Build a ServiceSpec from a requires_service dict; None on unusable input."""
    if not isinstance(block, dict):
        return None
    svc_name = str(block.get("name") or name)
    ready = block.get("ready") or {}
    if not isinstance(ready, dict):
        ready = {}
    cmd = block.get("cmd") or []
    if not isinstance(cmd, list):
        cmd = []
    env_block = block.get("env") or {}
    if not isinstance(env_block, dict):
        env_block = {}
    return ServiceSpec(
        name=svc_name,
        cwd=str(block.get("cwd") or ""),
        cmd=[str(c) for c in cmd],
        env={str(k): str(v) for k, v in env_block.items()},
        ready_tcp=str(ready.get("tcp") or ""),
        ready_http=str(ready.get("http") or ""),
        ready_http_bearer_env=str(ready.get("http_bearer_env") or ""),
        timeout_s=_as_int(block.get("timeout_s"), DEFAULT_TIMEOUT_S),
        secrets=[str(s) for s in (block.get("secrets") or [])],
    )


def _as_int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def expand_value(value: str) -> str:
    """Expand ${VAR} / ${VAR:-default} and a leading ~ in a config string."""
    def _sub(match: re.Match) -> str:
        var, default = match.group(1), match.group(2)
        val = os.environ.get(var)
        if val is None or val == "":
            return default if default is not None else ""
        return val

    out = _VAR_PATTERN.sub(_sub, value)
    if out.startswith("~"):
        out = str(Path.home() / out[1:].removeprefix("/")) if out != "~" else str(Path.home())
    return out


def collect_service_specs(model_defs) -> dict[str, ServiceSpec]:
    """
    Collect distinct ServiceSpecs from hydrated ModelDef objects (they carry
    .metadata.requires_service). Returns name -> spec; first definition wins.
    """
    specs: dict[str, ServiceSpec] = {}
    for m in model_defs:
        meta = getattr(m, "metadata", None)
        block = getattr(meta, "requires_service", None)
        if not block:
            continue
        spec = spec_from_metadata(getattr(m, "model_name", ""), block)
        if spec and spec.name not in specs:
            specs[spec.name] = spec
    return specs


# --- secrets -------------------------------------------------------------

def secrets_file() -> Path:
    from .config import get_secrets_file
    return get_secrets_file()


def read_persisted_secret(var: str) -> str | None:
    """Read a var from ~/.config/run-claude/.secrets (plain or file: values)."""
    try:
        from .config import load_secrets
        return load_secrets(debug=False).get(var)
    except Exception:
        return None


def persist_secret(var: str, value: str, debug: bool = False) -> bool:
    """
    Append var: value to ~/.config/run-claude/.secrets (creating the file with
    0600 perms when missing). Never overwrites an existing key.
    """
    path = secrets_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        if re.search(rf"^{re.escape(var)}\s*:", existing, flags=re.MULTILINE):
            return True  # already there; do not clobber
        block = f"{var}: \"{value}\"\n"
        with open(path, "a", encoding="utf-8") as fh:
            if existing and not existing.endswith("\n"):
                fh.write("\n")
            fh.write(block)
        try:
            path.chmod(0o600)
        except OSError:
            pass
        return True
    except Exception as e:
        if debug:
            print(f"DEBUG: persist_secret({var}) failed: {e}", file=sys.stderr)
        return False


def resolve_secret(var: str, debug: bool = False) -> str | None:
    """
    Resolve a service secret: os.environ -> .secrets -> generate a fresh random
    value and persist it. Never logs or returns through a print.
    """
    val = os.environ.get(var)
    if val:
        return val
    val = read_persisted_secret(var)
    if val:
        os.environ[var] = val
        return val
    val = pysecrets.token_urlsafe(32)
    if persist_secret(var, val, debug=debug):
        os.environ[var] = val
        return val
    return None


# --- readiness -----------------------------------------------------------

def tcp_ready(addr: str, timeout_s: float = 1.0) -> bool:
    """True when host:port accepts a TCP connection (loopback-safe probe)."""
    try:
        import socket
        host, _, port = addr.rpartition(":")
        if not host or not port:
            return False
        with socket.create_connection((host, int(port)), timeout=timeout_s):
            return True
    except OSError:
        return False


def http_ready(url: str, bearer_env: str = "", timeout_s: float = 2.0) -> bool:
    """True when an HTTP GET returns any status < 500 (401 counts: auth is up)."""
    try:
        req = Request(url)
        if bearer_env:
            token = os.environ.get(bearer_env, "")
            if token:
                req.add_header("Authorization", f"Bearer {token}")
        with urlopen(req, timeout=timeout_s) as resp:
            return resp.status < 500
    except Exception:
        return False


def service_ready(spec: ServiceSpec) -> bool:
    if spec.ready_tcp and not tcp_ready(spec.ready_tcp):
        return False
    if spec.ready_http and not http_ready(spec.ready_http, spec.ready_http_bearer_env):
        return False
    if not spec.ready_tcp and not spec.ready_http:
        return False  # no probe configured -> cannot claim readiness
    return True


# --- pid bookkeeping ------------------------------------------------------

def read_pid(spec: ServiceSpec) -> int | None:
    try:
        pid = int(spec.pid_file.read_text(encoding="utf-8").strip())
        return pid if pid > 0 else None
    except (OSError, ValueError):
        return None


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except (OSError, OverflowError):
        return False


def wait_until_ready(spec: ServiceSpec) -> bool:
    """Poll the readiness probe for up to spec.timeout_s."""
    deadline = time.monotonic() + max(1, spec.timeout_s)
    while time.monotonic() < deadline:
        if service_ready(spec):
            return True
        time.sleep(_POLL_INTERVAL_S)
    return service_ready(spec)


# --- ensure ----------------------------------------------------------------

def spawn_service(spec: ServiceSpec, env: dict[str, str], debug: bool = False) -> int | None:
    """Spawn the service detached; returns the pid or None on failure."""
    SERVICE_STATE_DIR.mkdir(parents=True, exist_ok=True)
    cwd = expand_value(spec.cwd) if spec.cwd else None
    try:
        log_fh = open(spec.log_file, "ab", buffering=0)
    except OSError as e:
        if debug:
            print(f"DEBUG: cannot open {spec.log_file}: {e}", file=sys.stderr)
        return None
    try:
        proc = subprocess.Popen(
            [expand_value(c) if isinstance(c, str) else c for c in spec.cmd],
            cwd=cwd or None,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except Exception as e:
        log_fh.close()
        if debug:
            print(f"DEBUG: spawn failed for {spec.name}: {e}", file=sys.stderr)
        return None
    finally:
        log_fh.close()
    try:
        spec.pid_file.write_text(str(proc.pid), encoding="utf-8")
    except OSError:
        pass
    return proc.pid


def ensure_service(spec: ServiceSpec, debug: bool = False) -> tuple[str, str]:
    """
    Ensure one service is running + ready.

    Returns (status, detail): status in {"ready", "started", "warning"} —
    "warning" never raises; callers treat it as continue-with-note.
    """
    # 1. Resolve declared secrets first (may generate + persist e.g. JIMMY_MW_TOKEN).
    for var in spec.secrets:
        if not resolve_secret(var, debug=debug):
            return ("warning", f"service '{spec.name}': could not resolve secret {var} — skipped")

    # 2. Build the child env: process env + expanded service env.
    env = dict(os.environ)
    for k, v in spec.env.items():
        env[k] = expand_value(v)

    # 3. Already ready? Nothing to do.
    if service_ready(spec):
        return ("ready", f"service '{spec.name}' already ready")

    # 4. Pid file alive but not ready yet -> wait for the existing process,
    #    never spawn a second copy.
    pid = read_pid(spec)
    if pid is not None and pid_alive(pid):
        if wait_until_ready(spec):
            return ("started", f"service '{spec.name}' (pid {pid}) became ready")
        return ("warning", f"service '{spec.name}' (pid {pid}) alive but not ready after {spec.timeout_s}s — continuing without it")

    # 5. Validate the launch recipe.
    if not spec.cmd:
        return ("warning", f"service '{spec.name}': no cmd configured — skipped")
    cwd = expand_value(spec.cwd) if spec.cwd else ""
    if spec.cwd and not Path(cwd).is_dir():
        return ("warning", f"service '{spec.name}': cwd {cwd} does not exist — skipped")

    # 6. Spawn detached + wait for readiness.
    spawned = spawn_service(spec, env, debug=debug)
    if spawned is None:
        return ("warning", f"service '{spec.name}': failed to spawn — continuing without it")
    if wait_until_ready(spec):
        return ("started", f"service '{spec.name}' started (pid {spawned}, log {spec.log_file})")
    return ("warning", f"service '{spec.name}' (pid {spawned}) did not become ready within {spec.timeout_s}s — continuing without it")


def ensure_services(model_defs, debug: bool = False) -> list[tuple[str, str]]:
    """
    Ensure every distinct service required by the referenced models.

    Args:
        model_defs: hydrated ModelDef objects (or anything with .metadata).
        debug: extra stderr detail.

    Returns a list of (status, detail) tuples; warnings are ALSO printed here
    (one line each) because callers just continue on them.
    """
    results: list[tuple[str, str]] = []
    for spec in collect_service_specs(model_defs).values():
        try:
            status, detail = ensure_service(spec, debug=debug)
        except Exception as e:
            status, detail = "warning", f"service '{spec.name}': ensure failed: {e}"
        if status == "warning":
            print(f"Warning: {detail}", file=sys.stderr)
        elif debug:
            print(f"[SERVICES] {detail}", file=sys.stderr)
        results.append((status, detail))
    return results


def services_status(model_defs, debug: bool = False) -> list[tuple[str, str]]:
    """Report-only pass: no spawn, no secret generation. (name, state) per spec."""
    out = []
    for spec in collect_service_specs(model_defs).values():
        if service_ready(spec):
            out.append((spec.name, "ready"))
            continue
        pid = read_pid(spec)
        if pid is not None and pid_alive(pid):
            out.append((spec.name, f"process alive (pid {pid}) but not ready"))
        else:
            out.append((spec.name, "not running"))
    return out
