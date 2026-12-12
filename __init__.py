"""SSH Environments: servers saved once (password in the Keychain) and attached to conversations."""
from __future__ import annotations

import getpass
import shlex

from . import runner, store, tools


def _line(env: dict) -> str:
    port = "" if env["port"] == 22 else f":{env['port']}"
    return f"{env['name']}  {runner.target(env)}{port}" + (f"  ({env['cwd']})" if env["cwd"] else "")


def _context(*, session_id="", parent_session_id="", is_first_turn=False, platform="", **_):
    """Tells the model on every turn which servers it has (never the passwords)."""
    if is_first_turn and not parent_session_id and platform in ("desktop", "local", "tui"):
        store.claim_pending(session_id)
    envs = store.attached(session_id, parent_session_id)
    if not envs:
        return None
    return {"context": "SSH environments attached to this conversation (use ssh_exec and ssh_copy, access is already "
                       "configured):\n" + "\n".join(f"- {_line(e)}" for e in envs)}


def _forget(*, session_id="", deleted_ids=None, reason="", **_):
    if "archiv" not in str(reason):
        store.forget_sessions([s for s in [session_id, *(deleted_ids or [])] if s])


HELP = ("/ssh: list environments\n/ssh add <name> [name...]: attach to this conversation\n"
        "/ssh remove <name> [name...]: detach\n/ssh test <name>: test the sign-in\n"
        "To create one: the SSH button next to the message box, or `hermes ssh-environments add` in a terminal. "
        "Never type passwords in the chat.")


def _slash(raw: str, *, session_id: str = "", **_) -> str:
    try:
        words = shlex.split(raw or "")
        verb, names = (words[0].lower(), words[1:]) if words else ("list", [])
        envs, current = store.load()["envs"], store.attached(session_id)
        if verb == "list":
            if not envs:
                return "No SSH environments saved.\n" + HELP
            return "\n".join(f"{'[x]' if e in current else '[ ]'} {_line(e)}" for e in envs)
        if verb not in ("add", "remove", "test") or not names:
            return HELP
        chosen = store.find(names, envs)
        if verb == "test":
            return "\n".join(f"{e['name']}: {'signed in' if (r := runner.test(e))['ok'] else r['message']}"
                             for e in chosen)
        keep = [e for e in current if e not in chosen] + (chosen if verb == "add" else [])
        store.set_attached(session_id, [e["id"] for e in keep])
        return "Attached to this conversation: " + (", ".join(e["name"] for e in keep) or "none")
    except (store.EnvError, ValueError) as exc:
        return str(exc)


def _cli_setup(parser) -> None:
    subs = parser.add_subparsers(dest="ssh_action")
    subs.add_parser("list", help="List environments")
    subs.add_parser("add", help="Add an environment (asks for the password without showing it)")
    for verb, text in (("test", "Test the sign-in"), ("delete", "Delete an environment and its password")):
        subs.add_parser(verb, help=text).add_argument("name")
    parser.set_defaults(func=_cli)


def _cli(args) -> None:
    action = getattr(args, "ssh_action", None) or "list"
    try:
        envs = store.load()["envs"]
        if action == "list":
            print("\n".join(map(_line, envs)) or "No SSH environments saved.")
        elif action == "add":
            raw = {"host": input("Address: "), "user": input("User: "), "port": input("Port [22]: "),
                   "name": input("Name [same as address]: "), "cwd": input("Initial folder (optional): ")}
            raw["password"] = getpass.getpass("Password (empty = SSH key): ")
            raw["auth"] = "password" if raw["password"] else "key"
            env = store.save_env(raw)
            result = runner.test(env)
            print(f"Saved {env['name']}. " + ("Signed in." if result["ok"] else result["message"]))
        else:
            env = store.find([args.name], envs)[0]
            if action == "test":
                result = runner.test(env)
                print("Signed in." if result["ok"] else result["message"])
            else:
                runner.disconnect(env)
                store.delete_env(env["id"])
                print(f"Deleted {env['name']}.")
    except store.EnvError as exc:
        print(exc)


def register(ctx) -> None:
    ssh_exec, ssh_copy = tools.make_handlers(ctx)
    ctx.register_tool(name="ssh_exec", toolset=tools.TOOLSET, schema=tools.SSH_EXEC, handler=ssh_exec)
    ctx.register_tool(name="ssh_copy", toolset=tools.TOOLSET, schema=tools.SSH_COPY, handler=ssh_copy)
    ctx.register_hook("pre_llm_call", _context)
    ctx.register_hook("on_session_delete", _forget)
    ctx.register_command("ssh", _slash, description="SSH environments for this conversation",
                         args_hint="[list|add|remove|test] [name...]")
    ctx.register_cli_command(name="ssh-environments", help="SSH work environments", setup_fn=_cli_setup, handler_fn=_cli)
