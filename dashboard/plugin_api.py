"""Desktop app routes: /api/plugins/ssh-environments/... Passwords go in and never come out."""
import hashlib
import importlib
import importlib.util
import sys
from pathlib import Path

from fastapi import APIRouter, Body
from fastapi.responses import JSONResponse

# Hermes loads this file on its own, so the plugin package has to be loaded by path.
_ROOT = Path(__file__).resolve().parents[1]
_PKG = "_ssh_environments_" + hashlib.sha256(str(_ROOT).encode()).hexdigest()[:12]
if _PKG not in sys.modules:
    _spec = importlib.util.spec_from_loader(_PKG, loader=None, is_package=True)
    _package = importlib.util.module_from_spec(_spec)
    _package.__path__ = [str(_ROOT)]
    sys.modules[_PKG] = _package
store = importlib.import_module(".store", _PKG)
runner = importlib.import_module(".runner", _PKG)

router = APIRouter()


def _state(session: str) -> dict:
    return {"envs": store.load()["envs"], "attached": [e["id"] for e in store.attached(session)]}


def _failed(exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=400)


# def, not async def: the Keychain and ssh block, and FastAPI runs these in a thread.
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
    return runner.test(env) if env else {"ok": False, "message": "This environment no longer exists."}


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
