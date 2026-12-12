"""Rotte della app desktop: /api/plugins/ssh-ambienti/... Le password entrano, non escono mai."""
import hashlib
import importlib
import importlib.util
import sys
from pathlib import Path

from fastapi import APIRouter, Body
from fastapi.responses import JSONResponse

# Hermes carica questo file da solo: il pacchetto del plugin va caricato per percorso.
_ROOT = Path(__file__).resolve().parents[1]
_PKG = "_ssh_ambienti_" + hashlib.sha256(str(_ROOT).encode()).hexdigest()[:12]
if _PKG not in sys.modules:
    _spec = importlib.util.spec_from_loader(_PKG, loader=None, is_package=True)
    _package = importlib.util.module_from_spec(_spec)
    _package.__path__ = [str(_ROOT)]
    sys.modules[_PKG] = _package
store = importlib.import_module(".store", _PKG)
runner = importlib.import_module(".runner", _PKG)

router = APIRouter()


def _state(session: str) -> dict:
    data = store.load()
    return {
        "envs": store.effective_envs(data.get("default_ids")),
        "attached": [e["id"] for e in store.attached(session)],
        "default_ids": data.get("default_ids", []),
    }


@router.put("/defaults")
def set_defaults(body: dict = Body(...)):
    """Imposta la lista di server predefiniti per questo profilo."""
    try:
        new_ids = [str(i) for i in body.get("ids") or []]
        data = store.load()
        # Validazione: gli ID devono corrispondere ad ambienti esistenti
        known = {e["id"] for e in data["envs"]}
        for i in new_ids:
            if i not in known:
                raise store.EnvError(f"ID {i} non corrisponde a un ambiente esistente.")
        data["default_ids"] = new_ids
        store._write(data_dir() / "ambienti.json", data)
        return {"ok": True}
    except store.EnvError as exc:
        return _failed(exc)


@router.delete("/defaults")
def reset_defaults():
    """Reseta la lista di server predefiniti (non rimuove nulla)."""
    try:
        data = store.load()
        data["default_ids"] = []
        store._write(data_dir() / "ambienti.json", data)
        return {"ok": True}
    except store.EnvError as exc:
        return _failed(exc)


def _failed(exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=400)


# def e non async def: portachiavi e ssh bloccano, FastAPI le esegue in un thread.
@router.get("/state")
def state(session: str = ""):
    return _state(session)


@router.post("/envs")
def save(body: dict = Body(...)):
    try:
        old = next((e for e in store.load()["envs"] if e["id"] == body.get("id")), None)
        env = store.save_env(body)
        if old:
            runner.disconnect(old)
        return {"env": env, "test": runner.test(env)}
    except store.EnvError as exc:
        return _failed(exc)


@router.delete("/envs/{env_id}")
def delete(env_id: str):
    env = next((e for e in store.load()["envs"] if e["id"] == env_id), None)
    if env:
        runner.disconnect(env)
        store.delete_env(env_id)
    return {"ok": True}


@router.post("/envs/{env_id}/test")
def test(env_id: str):
    env = next((e for e in store.load()["envs"] if e["id"] == env_id), None)
    return runner.test(env) if env else {"ok": False, "message": "Questo ambiente non esiste più."}


@router.post("/attach")
def attach(body: dict = Body(...)):
    try:
        session = str(body.get("session") or "")
        store.set_attached(session, [str(i) for i in body.get("ids") or []])
        return _state(session)
    except store.EnvError as exc:
        return _failed(exc)


@router.post("/pending")
def pending(body: dict = Body(...)):
    store.set_pending([str(i) for i in body.get("ids") or []])
    return {"ok": True}
