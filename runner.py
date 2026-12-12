"""Runs commands and copies with the system ssh/scp clients, on several environments in parallel."""
from __future__ import annotations

import hashlib
import os
import shlex
import subprocess
import tempfile
import time
from pathlib import Path

from . import store

ASKPASS = Path(__file__).resolve().parent / "askpass.sh"
OUTPUT_LIMIT = 40_000          # total characters returned to the model, split between environments
_PASS_ENV = ("HOME", "PATH", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "SSH_AUTH_SOCK")


def target(env: dict) -> str:
    return f"{env['user']}@{env['host']}"


def _socket(env: dict) -> Path | None:
    """Socket of the shared connection. `rev` changes on every edit, so an old sign-in is never reused."""
    directory = Path(f"/tmp/hermes-sshenv-{os.getuid()}")  # short: Unix sockets are limited to 104 bytes
    try:
        directory.mkdir(mode=0o700, exist_ok=True)
        info = directory.lstat()
    except OSError:
        return None
    if directory.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        return None
    key = f"{env['id']}:{env['rev']}:{target(env)}:{env['port']}"
    return directory / hashlib.sha256(key.encode()).hexdigest()[:16]


def _options(env: dict, port_flag: str) -> list[str]:
    opts = ["StrictHostKeyChecking=accept-new", "ConnectTimeout=10", "ServerAliveInterval=15",
            "ServerAliveCountMax=3", "NumberOfPasswordPrompts=1"]
    if env["auth"] == "password":
        opts += ["PubkeyAuthentication=no", "PreferredAuthentications=password,keyboard-interactive"]
    else:
        opts += ["BatchMode=yes"]
    if sock := _socket(env):
        opts += [f"ControlPath={sock}", "ControlMaster=auto", "ControlPersist=300"]
    args = [arg for opt in opts for arg in ("-o", opt)] + [port_flag, str(env["port"])]
    if env["auth"] == "key" and env["key_path"]:
        args += ["-i", str(Path(env["key_path"]).expanduser())]
    return args


def _client_env(env: dict) -> dict:
    client = {k: os.environ[k] for k in _PASS_ENV if k in os.environ}
    if env["auth"] == "password":
        client |= {"SSH_ASKPASS": str(ASKPASS), "SSH_ASKPASS_REQUIRE": "force", "HERMES_SSH_ENV_ID": env["id"]}
    return client


def ssh_argv(env: dict, command: str) -> list[str]:
    return ["ssh", "-T", *_options(env, "-p"), "--", target(env), command]


def scp_argv(env: dict, *, upload: bool, local: str, remote: str) -> list[str]:
    host = f"[{env['host']}]" if ":" in env["host"] and not env["host"].startswith("[") else env["host"]
    there = f"{env['user']}@{host}:{remote}"
    return ["scp", "-r", "-q", *_options(env, "-P"), "--", *((local, there) if upload else (there, local))]


def with_cwd(command: str, cwd: str) -> str:
    if not cwd:
        return command
    if cwd == "~" or cwd.startswith("~/"):  # the tilde must stay outside the quotes
        quoted = "~" + (f"/{shlex.quote(cwd[2:])}" if cwd[2:] else "")
    else:
        quoted = shlex.quote(cwd)
    return f"cd {quoted} || exit 1\n{command}"


def _read_capped(fh, limit: int) -> str:
    size = fh.seek(0, os.SEEK_END)
    if size <= limit:
        fh.seek(0)
        return fh.read().decode(errors="replace")
    half = limit // 2
    fh.seek(0)
    head = fh.read(half)
    fh.seek(size - half)
    return f"{head.decode(errors='replace')}\n[... {size - limit} bytes omitted ...]\n{fh.read().decode(errors='replace')}"


def _explain(env: dict, stderr: str) -> str:
    low = stderr.lower()
    where = f"{target(env)}:{env['port']}"
    if "host identification has changed" in low or "host key verification failed" in low:
        return (f"The host key of {where} differs from the known one: connection refused. If the server was "
                f"reinstalled, the user can remove the old key with ssh-keygen -R.")
    if "permission denied" in low or "too many authentication failures" in low:
        return f"Access denied to {where}: " + (
            "wrong password, or password sign-in is disabled on the server."
            if env["auth"] == "password" else "key not accepted.")
    if "could not resolve" in low:
        return f"Address {env['host']} not found."
    if "refused" in low:
        return f"{where} refuses the connection: check the port and the SSH service."
    if "timed out" in low or "no route" in low or "unreachable" in low or "host is down" in low:
        return f"{where} is unreachable: check the network or VPN."
    return ""


def run_all(jobs: list[tuple[dict, list[str]]], timeout: float) -> list[dict]:
    """Starts all processes together and watches them from the same thread, so /stop stops them all."""
    from tools.interrupt import is_interrupted
    running = []
    for env, argv in jobs:
        out, err = tempfile.TemporaryFile(), tempfile.TemporaryFile()
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=err, env=_client_env(env),
                                start_new_session=True)
        running.append((env, proc, out, err))
    deadline, stopped = time.monotonic() + timeout, ""
    while any(proc.poll() is None for _, proc, _, _ in running):
        stopped = "interrupted by the user" if is_interrupted() else (
            f"timed out after {int(timeout)} s" if time.monotonic() > deadline else "")
        if stopped:
            break
        time.sleep(0.05)
    results = []
    share = max(4_000, OUTPUT_LIMIT // max(1, len(running)))
    for env, proc, out, err in running:
        unfinished = proc.poll() is None
        if unfinished:
            proc.kill()
            proc.wait()
        stdout, stderr = _read_capped(out, share), _read_capped(err, share // 4)
        out.close()
        err.close()
        result = {"host": env["name"], "exit_code": None if unfinished else proc.returncode, "output": stdout}
        if stderr.strip():
            result["stderr"] = stderr
        if unfinished:
            result["error"] = f"Command {stopped}. It may still be running on the server."
        elif proc.returncode != 0 and (why := _explain(env, stderr)) and (proc.returncode == 255 or argv_is_scp(proc)):
            result["error"] = why
        results.append(result)
    return results


def argv_is_scp(proc: subprocess.Popen) -> bool:
    return proc.args[0] == "scp"


def test(env: dict) -> dict:
    disconnect(env)  # test the real sign-in, not a connection that is already open
    result = run_all([(env, ssh_argv(env, "echo hermes-ok"))], timeout=25)[0]
    ok = result["exit_code"] == 0 and "hermes-ok" in result["output"]
    message = "" if ok else (result.get("error") or result.get("stderr", "").strip()[-300:] or "Connection failed.")
    return {"ok": ok, "message": message}


def disconnect(env: dict) -> None:
    sock = _socket(env)
    if sock and sock.exists():
        subprocess.run(["ssh", "-o", f"ControlPath={sock}", "-O", "exit", "--", target(env)],
                       capture_output=True, stdin=subprocess.DEVNULL, timeout=5)
