"""Saved environments, passwords in the Keychain, and which environments each conversation uses.

The JSON file never contains passwords. It is shared by the agent's tools and the app's routes
(two copies of this module in the same process), so every change goes through a file lock and an
atomic replace.
"""
from __future__ import annotations

import base64
import contextlib
import fcntl
import json
import os
import re
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

PLUGIN = "ssh-environments"
KEYCHAIN_SERVICE = "hermes-ssh-environments"
PENDING_TTL = 60          # seconds between sending the first message and the start of its turn
MAX_ATTACHMENTS = 500     # conversations remembered

_HOST = re.compile(r"^[A-Za-z0-9_\[][A-Za-z0-9_.:\[\]%-]{0,253}$")
_USER = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.@\\$+-]{0,63}$")
_NAME = re.compile(r"^[\w][\w .-]{0,39}$")


class EnvError(ValueError):
    """An error to show to the user as it is."""


def data_dir() -> Path:
    from plugins.plugin_storage import plugin_data_dir
    return Path(plugin_data_dir(PLUGIN))


@contextlib.contextmanager
def _locked():
    directory = data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    with open(directory / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield directory / "environments.json"


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = {}
    data.setdefault("envs", [])
    data.setdefault("attached", {})
    data.setdefault("pending", None)
    return data


def _write(path: Path, data: dict) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".environments-")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load() -> dict:
    return _read(data_dir() / "environments.json")


# --- Keychain ---------------------------------------------------------------------------------

def set_password(env_id: str, password: str) -> None:
    # The command goes through stdin (`security -i`), so the password never shows in the process list.
    encoded = base64.b64encode(password.encode()).decode()
    command = f"add-generic-password -U -s {KEYCHAIN_SERVICE} -a {env_id} -w {encoded}\n"
    subprocess.run(["/usr/bin/security", "-i"], input=command, text=True, capture_output=True, timeout=20)
    check = subprocess.run(
        ["/usr/bin/security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", env_id, "-w"],
        capture_output=True, text=True, timeout=20)
    if check.stdout.strip() != encoded:
        raise EnvError("The macOS Keychain did not save the password. Unlock it and try again.")


def delete_password(env_id: str) -> None:
    subprocess.run(["/usr/bin/security", "delete-generic-password", "-s", KEYCHAIN_SERVICE, "-a", env_id],
                   capture_output=True, timeout=20)


# --- Environments -----------------------------------------------------------------------------

def _clean(raw: dict) -> dict:
    text = {k: str(raw.get(k) or "").strip() for k in ("name", "host", "user", "auth", "key_path", "cwd")}
    if not _HOST.match(text["host"]):
        raise EnvError("Invalid address: enter a host name or an IP, without spaces.")
    if not _USER.match(text["user"]):
        raise EnvError("Invalid user.")
    text["name"] = text["name"] or text["host"]
    if not _NAME.match(text["name"]):
        raise EnvError("Invalid name: at most 40 characters among letters, digits, spaces, dots and dashes.")
    try:
        port = int(raw.get("port") or 22)
    except (TypeError, ValueError):
        port = 0
    if not 1 <= port <= 65535:
        raise EnvError("Invalid port: it must be between 1 and 65535.")
    if text["auth"] not in ("password", "key"):
        raise EnvError("Choose password or key sign-in.")
    if "\n" in text["cwd"] or "\0" in text["cwd"]:
        raise EnvError("Invalid initial folder.")
    if text["auth"] == "key" and text["key_path"] and not Path(text["key_path"]).expanduser().is_file():
        raise EnvError("The key file does not exist.")
    return {**text, "port": port}


def save_env(raw: dict) -> dict:
    """Create or edit an environment. An empty `password` when editing keeps the saved one."""
    password = str(raw.get("password") or "")
    if any(c in password for c in "\n\r\0"):
        raise EnvError("The password cannot contain line breaks.")
    env = _clean(raw)
    env_id = str(raw.get("id") or "")
    with _locked() as path:
        data = _read(path)
        previous = next((e for e in data["envs"] if e["id"] == env_id), None)
        if env_id and previous is None:
            raise EnvError("This environment no longer exists.")
        if any(e["name"].casefold() == env["name"].casefold() and e["id"] != env_id for e in data["envs"]):
            raise EnvError(f"An environment named \"{env['name']}\" already exists.")
        if env["auth"] == "password" and not password:
            if previous is None or previous["auth"] != "password":
                raise EnvError("Enter the password.")
            # The saved password belongs to that server: never send it to another address.
            if (previous["host"], previous["port"], previous["user"]) != (env["host"], env["port"], env["user"]):
                raise EnvError("The server or user changed: enter the password again.")
        env["id"] = env_id or uuid.uuid4().hex[:12]
        env["rev"] = (previous or {}).get("rev", 0) + 1
        if env["auth"] == "password" and password:
            set_password(env["id"], password)
        elif env["auth"] == "key" and previous and previous["auth"] == "password":
            delete_password(env["id"])
        if previous:
            data["envs"][data["envs"].index(previous)] = env
        else:
            data["envs"].append(env)
        _write(path, data)
    return env


def delete_env(env_id: str) -> dict | None:
    with _locked() as path:
        data = _read(path)
        env = next((e for e in data["envs"] if e["id"] == env_id), None)
        if env is None:
            return None
        data["envs"].remove(env)
        for entry in data["attached"].values():
            entry["ids"] = [i for i in entry["ids"] if i != env_id]
        _write(path, data)
    delete_password(env_id)
    return env


def find(names: list[str], envs: list[dict]) -> list[dict]:
    """Environments by name (case-insensitive) or id, without duplicates."""
    found: list[dict] = []
    for name in names:
        key = str(name).strip().casefold()
        env = next((e for e in envs if key in (e["name"].casefold(), e["id"])), None)
        if env is None:
            known = ", ".join(e["name"] for e in envs) or "none"
            raise EnvError(f"Environment \"{name}\" not found. Available: {known}.")
        if env not in found:
            found.append(env)
    return found


# --- Environments attached to a conversation ---------------------------------------------------

def attached(*session_ids: str) -> list[dict]:
    data = load()
    wanted: list[str] = []
    for sid in dict.fromkeys(s for s in session_ids if s):
        wanted += data["attached"].get(sid, {}).get("ids", [])
    return [e for e in data["envs"] if e["id"] in wanted]


def set_attached(session_id: str, env_ids: list[str]) -> None:
    if not session_id:
        raise EnvError("This conversation has not started yet: send a message first.")
    with _locked() as path:
        data = _read(path)
        known = {e["id"] for e in data["envs"]}
        data["attached"].pop(session_id, None)
        ids = [i for i in dict.fromkeys(env_ids) if i in known]
        if ids:
            data["attached"][session_id] = {"ids": ids, "at": time.time()}
        if len(data["attached"]) > MAX_ATTACHMENTS:
            newest = sorted(data["attached"].items(), key=lambda kv: kv[1]["at"])[-MAX_ATTACHMENTS:]
            data["attached"] = dict(newest)
        _write(path, data)


def forget_sessions(session_ids: list[str]) -> None:
    with _locked() as path:
        data = _read(path)
        if any(data["attached"].pop(sid, None) for sid in session_ids):
            _write(path, data)


def set_pending(env_ids: list[str]) -> None:
    """Chosen in a new chat, before it has an id: the first turn that starts claims them."""
    with _locked() as path:
        data = _read(path)
        data["pending"] = {"ids": list(env_ids), "at": time.time()} if env_ids else None
        _write(path, data)


def claim_pending(session_id: str) -> None:
    pending = load()["pending"]
    if not pending:
        return
    with _locked() as path:
        data = _read(path)
        pending, data["pending"] = data["pending"], None
        _write(path, data)
    if pending and time.time() - pending["at"] < PENDING_TTL:
        set_attached(session_id, pending["ids"])
