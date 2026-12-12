"""Ambienti salvati, password nel Portachiavi, e quali ambienti usa ogni conversazione.

Il file JSON non contiene mai password. È condiviso fra gli strumenti dell'agente e le rotte
della app (due copie di questo modulo nello stesso processo), quindi ogni modifica passa da un
lock su file e da una sostituzione atomica.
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

PLUGIN = "ssh-ambienti"
KEYCHAIN_SERVICE = "hermes-ssh-ambienti"
PENDING_TTL = 60          # secondi fra l'invio del primo messaggio e l'avvio del turno
MAX_ATTACHMENTS = 500     # conversazioni ricordate

_HOST = re.compile(r"^[A-Za-z0-9_\[][A-Za-z0-9_.:\[\]%-]{0,253}$")
_USER = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.@\\$+-]{0,63}$")
_NAME = re.compile(r"^[\w][\w .-]{0,39}$")


class EnvError(ValueError):
    """Errore da mostrare così com'è all'utente."""


def data_dir() -> Path:
    from plugins.plugin_storage import plugin_data_dir
    return Path(plugin_data_dir(PLUGIN))


@contextlib.contextmanager
def _locked():
    directory = data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    with open(directory / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield directory / "ambienti.json"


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
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".ambienti-")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load() -> dict:
    data = _read(data_dir() / "ambienti.json")
    data.setdefault("default_ids", [])  # fallback per file esistenti
    return data


def effective_envs(default_ids: list[str] | None = None) -> list[dict]:
    """Ritorna tutti gli ambienti, inclusi i default quando non sono sovrascritti."""
    data = load()
    wanted = set(data.get("default_ids", []))
    for entry in data.get("attached", {}).values():
        wanted.update(entry.get("ids", []))
    return [e for e in data["envs"] if e["id"] in wanted]


# --- Portachiavi ------------------------------------------------------------------------------

def set_password(env_id: str, password: str) -> None:
    # Il comando passa da stdin (`security -i`), così la password non compare fra i processi.
    encoded = base64.b64encode(password.encode()).decode()
    command = f"add-generic-password -U -s {KEYCHAIN_SERVICE} -a {env_id} -w {encoded}\n"
    subprocess.run(["/usr/bin/security", "-i"], input=command, text=True, capture_output=True, timeout=20)
    check = subprocess.run(
        ["/usr/bin/security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", env_id, "-w"],
        capture_output=True, text=True, timeout=20)
    if check.stdout.strip() != encoded:
        raise EnvError("Il Portachiavi di macOS non ha salvato la password. Sbloccalo e riprova.")


def delete_password(env_id: str) -> None:
    subprocess.run(["/usr/bin/security", "delete-generic-password", "-s", KEYCHAIN_SERVICE, "-a", env_id],
                   capture_output=True, timeout=20)


# --- Ambienti ---------------------------------------------------------------------------------

def _clean(raw: dict) -> dict:
    text = {k: str(raw.get(k) or "").strip() for k in ("name", "host", "user", "auth", "key_path", "cwd")}
    if not _HOST.match(text["host"]):
        raise EnvError("Indirizzo non valido: scrivi un nome host o un IP, senza spazi.")
    if not _USER.match(text["user"]):
        raise EnvError("Utente non valido.")
    text["name"] = text["name"] or text["host"]
    if not _NAME.match(text["name"]):
        raise EnvError("Nome non valido: massimo 40 caratteri fra lettere, numeri, spazi, punti e trattini.")
    try:
        port = int(raw.get("port") or 22)
    except (TypeError, ValueError):
        port = 0
    if not 1 <= port <= 65535:
        raise EnvError("Porta non valida: deve essere fra 1 e 65535.")
    if text["auth"] not in ("password", "key"):
        raise EnvError("Scegli l'accesso con password o con chiave.")
    if "\n" in text["cwd"] or "\0" in text["cwd"]:
        raise EnvError("Cartella iniziale non valida.")
    if text["auth"] == "key" and text["key_path"] and not Path(text["key_path"]).expanduser().is_file():
        raise EnvError("Il file della chiave non esiste.")
    return {**text, "port": port}


def save_env(raw: dict) -> dict:
    """Crea o modifica un ambiente. `password` vuota in modifica = tieni quella salvata."""
    password = str(raw.get("password") or "")
    if any(c in password for c in "\n\r\0"):
        raise EnvError("La password non può contenere a capo.")
    env = _clean(raw)
    env_id = str(raw.get("id") or "")
    with _locked() as path:
        data = _read(path)
        previous = next((e for e in data["envs"] if e["id"] == env_id), None)
        if env_id and previous is None:
            raise EnvError("Questo ambiente non esiste più.")
        if any(e["name"].casefold() == env["name"].casefold() and e["id"] != env_id for e in data["envs"]):
            raise EnvError(f"Esiste già un ambiente chiamato «{env['name']}».")
        if env["auth"] == "password" and not password:
            if previous is None or previous["auth"] != "password":
                raise EnvError("Scrivi la password.")
            # La password salvata vale per quel server: non va mandata a un altro indirizzo.
            if (previous["host"], previous["port"], previous["user"]) != (env["host"], env["port"], env["user"]):
                raise EnvError("Hai cambiato server o utente: riscrivi la password.")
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
    """Ambienti per nome (senza maiuscole/minuscole) o id, senza doppioni."""
    found: list[dict] = []
    for name in names:
        key = str(name).strip().casefold()
        env = next((e for e in envs if key in (e["name"].casefold(), e["id"])), None)
        if env is None:
            known = ", ".join(e["name"] for e in envs) or "nessuno"
            raise EnvError(f"Ambiente «{name}» non trovato. Disponibili: {known}.")
        if env not in found:
            found.append(env)
    return found


# --- Ambienti collegati alla conversazione ----------------------------------------------------

def attached(*session_ids: str) -> list[dict]:
    data = load()
    wanted: list[str] = []
    for sid in dict.fromkeys(s for s in session_ids if s):
        wanted += data["attached"].get(sid, {}).get("ids", [])
    return [e for e in data["envs"] if e["id"] in wanted]


def set_attached(session_id: str, env_ids: list[str]) -> None:
    if not session_id:
        raise EnvError("Questa conversazione non è ancora iniziata: scrivi prima un messaggio.")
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
    """Scelti in una chat nuova, prima che esista il suo id: li prende il primo turno che parte."""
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
