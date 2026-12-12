"""End-to-end check against tests/server.py, with a temporary HERMES_HOME (the Keychain is the real one)."""
import importlib.util, json, os, subprocess, sys, tempfile, time
from pathlib import Path
root = Path(__file__).resolve().parents[1]
real_home = os.environ["HOME"]
tmp = tempfile.mkdtemp(prefix="sshenv-")
os.environ["HERMES_HOME"] = tmp
sys.path.insert(0, os.environ.get("HERMES_AGENT_DIR", f"{real_home}/.hermes/hermes-agent"))
spec = importlib.util.spec_from_file_location("sshenv", root / "__init__.py", submodule_search_locations=[str(root)])
pkg = importlib.util.module_from_spec(spec); sys.modules["sshenv"] = pkg; spec.loader.exec_module(pkg)
from sshenv import runner, store, tools
# test known_hosts: leave ~/.ssh/known_hosts alone
_orig = runner._options
runner._options = lambda env, flag: ["-o", f"UserKnownHostsFile={tmp}/known", *_orig(env, flag)]
class Ctx:
    redact_text = staticmethod(lambda text, **_: text)
ex, cp = tools.make_handlers(Ctx)
ex_, cp_ = (lambda a, **k: json.loads(ex(a, **k))), (lambda a, **k: json.loads(cp(a, **k)))
user = os.environ["USER"]; base = {"host": "127.0.0.1", "user": user, "auth": "password"}
made = []
def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name, "" if ok else detail); check.bad |= not ok
check.bad = False
def refuses(fn, *a):
    try: fn(*a); return False
    except store.EnvError: return True
try:
    one = store.save_env({**base, "name": "one", "port": 2201, "password": "pässw0rd 'one' $x"}); made.append(one)
    two = store.save_env({**base, "name": "two", "port": 2202, "password": "two", "cwd": "/private/tmp"}); made.append(two)
    check("sign-in with special characters", (r := runner.test(one))["ok"], r)
    check("sign-in to the second server", (r := runner.test(two))["ok"], r)
    raw = (store.data_dir() / "environments.json").read_text()
    check("password not in the file", "pässw0rd" not in raw and "password\": \"two" not in raw)
    r = ex_({"command": "pwd"}, session_id="s1")
    check("refused when not attached", "No SSH environment" in r.get("error", ""), r)
    store.set_attached("s1", [one["id"], two["id"]])
    r = ex_({"command": "pwd"}, session_id="s1")
    check("ambiguous with two servers", "Several environments" in r.get("error", ""), r)
    t = time.time(); r = ex_({"command": "sleep 1; pwd; echo e >&2; exit 3", "hosts": ["all"]}, session_id="s1"); t = time.time() - t
    check("parallel, cwd, exit code", t < 1.9 and [x["exit_code"] for x in r["results"]] == [3, 3]
          and r["results"][1]["output"] == "/private/tmp\n" and r["results"][0]["stderr"] == "e\n", (t, r))
    r = ex_({"command": "echo child", "hosts": ["one"]}, session_id="child", conversation_id="s1")
    check("subagent inherits", r["results"][0]["output"] == "child\n", r)
    r = ex_({"command": "sleep 20", "hosts": "one", "timeout": 1}, session_id="s1")
    check("timeout", "timed out" in r["results"][0].get("error", ""), r)
    # The guard's verdict only: the test server really runs commands on this Mac, so a dangerous
    # command must never be passed to ssh_exec here.
    check("shutdown blocked by the guard", bool(tools._guard("shutdown -h now", [one])))
    check("harmless command allowed", tools._guard("uptime", [one]) is None)
    src = Path(tmp, "test file.txt"); src.write_text("hello")
    r = cp_({"direction": "upload", "local_path": str(src), "remote_path": f"{tmp}/arrived.txt", "hosts": ["one"]}, session_id="s1")
    check("upload", Path(tmp, "arrived.txt").exists(), r)
    r = cp_({"direction": "download", "local_path": f"{tmp}/down.txt", "remote_path": f"{tmp}/arrived.txt", "hosts": ["two"]}, session_id="s1")
    check("download", Path(tmp, "down.txt").exists(), r)
    r = cp_({"direction": "upload", "local_path": f"{tmp}/.env", "remote_path": "/tmp/x", "hosts": ["one"]}, session_id="s1")
    check(".env upload refused", "error" in r, r)
    runner.disconnect(one)
    one = store.save_env({**one, "password": "wrong"})
    check("wrong password explained", "wrong password" in (r := runner.test(one))["message"], r)
    check("password never sent to another server", refuses(store.save_env, {**two, "host": "other.example", "password": ""}))
    check("duplicate name refused", refuses(store.save_env, {**base, "name": "ONE", "port": 22, "password": "x"}))
    check("option-like host refused", refuses(store.save_env, {**base, "name": "x", "host": "-oProxyCommand=x", "password": "x"}))
    store.set_pending([two["id"]])
    c = pkg._context(session_id="new", is_first_turn=True, platform="desktop")
    check("new chat choice claimed by the first turn", "two" in c["context"] and store.load()["pending"] is None, c)
    check("/ssh add and remove", "one" in pkg._slash("add one", session_id="z") and "none" in pkg._slash("remove one", session_id="z"))
    gone = two; runner.disconnect(two); store.delete_env(two["id"])
    left = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", store.KEYCHAIN_SERVICE, "-a", two["id"]], capture_output=True)
    check("delete cleans Keychain and chats", left.returncode != 0 and [e["name"] for e in store.attached("s1")] == ["one"])
finally:
    for env in made:
        runner.disconnect(env); store.delete_password(env["id"])
sys.exit(check.bad)
