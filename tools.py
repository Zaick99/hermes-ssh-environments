"""The agent's tools. They can only use environments attached to the conversation."""
from __future__ import annotations

import json
import os
import shlex

from . import runner, store

TOOLSET = "ssh"
MAX_TIMEOUT = 600

_HOSTS = {
    "type": "array", "items": {"type": "string"},
    "description": "Names of attached environments. Several names run in parallel. ['all'] = every attached one. "
                   "Can be omitted when only one is attached.",
}
SSH_EXEC = {
    "name": "ssh_exec",
    "description": "Runs a shell command on the SSH servers attached to this conversation, on several servers at "
                   "once if needed. Access is already configured: never ask for or write passwords. Every call starts "
                   "a new shell (cd and export do not persist). For long jobs use nohup or tmux on the server.",
    "parameters": {"type": "object", "required": ["command"], "properties": {
        "command": {"type": "string", "description": "Command to run on the server."},
        "hosts": _HOSTS,
        "cwd": {"type": "string", "description": "Remote folder to run it in (optional)."},
        "timeout": {"type": "integer", "description": f"Maximum seconds, default 120, at most {MAX_TIMEOUT}."},
    }},
}
SSH_COPY = {
    "name": "ssh_copy",
    "description": "Copies a file or folder between this Mac and the SSH servers attached to the conversation.",
    "parameters": {"type": "object", "required": ["direction", "local_path", "remote_path"], "properties": {
        "direction": {"type": "string", "enum": ["upload", "download"],
                      "description": "upload = from the Mac to the server, download = from the server to the Mac."},
        "local_path": {"type": "string", "description": "Absolute path on the Mac."},
        "remote_path": {"type": "string", "description": "Path on the server."},
        "hosts": {**_HOSTS, "description": _HOSTS["description"] + " Download accepts one server only."},
    }},
}


def _choose(args: dict, ids: tuple[str, ...]) -> list[dict]:
    available = store.attached(*ids)
    if not available:
        raise store.EnvError("No SSH environment is attached to this conversation. Ask the user to attach one with the "
                             "SSH button next to the message box, or with /ssh add <name>.")
    hosts = args.get("hosts")
    hosts = [hosts] if isinstance(hosts, str) else list(hosts or [])
    if [str(h).casefold() for h in hosts] == ["all"]:
        return available
    if not hosts:
        if len(available) > 1:
            raise store.EnvError("Several environments are attached: set hosts, or ['all']. Attached: "
                                 + ", ".join(e["name"] for e in available) + ".")
        return available
    return store.find(hosts, available)


def _guard(command: str, envs: list[dict]) -> str | None:
    """Same approval rules as the Hermes terminal. The first line tells the user where it will act."""
    if "HERMES_PLUGIN_HOST_LOG_LEVEL" in os.environ:
        # plugins.isolation: host. That process has nobody to ask for approval, so the guard could let
        # everything through: stop instead.
        return "ssh-environments does not work with plugins.isolation: host. It needs isolation: in_process."
    from tools.approval import check_all_command_guards
    where = ", ".join(f"{e['name']} ({runner.target(e)})" for e in envs)
    verdict = check_all_command_guards(f"# SSH on {where}\n{command}", "ssh")
    return None if verdict.get("approved") else (verdict.get("message") or "Command not approved.")


def _reply(results: list[dict], redact) -> str:
    for result in results:
        for key in ("output", "stderr"):
            if result.get(key):
                result[key] = redact(result[key])
    failed = [r["host"] for r in results if r["exit_code"] != 0]
    return json.dumps({"results": results, **({"failed": failed} if failed else {})}, ensure_ascii=False)


def make_handlers(ctx):
    def ssh_exec(args: dict, *, session_id: str = "", conversation_id: str = "", **_) -> str:
        try:
            command = args.get("command")
            if not isinstance(command, str) or not command.strip():
                raise store.EnvError("The command is missing.")
            envs = _choose(args, (session_id, conversation_id))
            timeout = max(1, min(int(args.get("timeout") or 120), MAX_TIMEOUT))
            if blocked := _guard(command, envs):
                return json.dumps({"error": blocked, "status": "blocked"}, ensure_ascii=False)
            jobs = [(e, runner.ssh_argv(e, runner.with_cwd(command, str(args.get("cwd") or e["cwd"])))) for e in envs]
            return _reply(runner.run_all(jobs, timeout), ctx.redact_text)
        except Exception as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

    def ssh_copy(args: dict, *, session_id: str = "", conversation_id: str = "", **_) -> str:
        try:
            from agent.file_safety import get_read_block_error, get_write_denied_error
            envs = _choose(args, (session_id, conversation_id))
            upload = args.get("direction") == "upload"
            if not upload and args.get("direction") != "download":
                raise store.EnvError("direction must be upload or download.")
            if not upload and len(envs) > 1:
                raise store.EnvError("Download accepts one server at a time.")
            local = os.path.expanduser(str(args.get("local_path") or ""))
            remote = str(args.get("remote_path") or "")
            if not os.path.isabs(local) or not remote:
                raise store.EnvError("An absolute local_path and a remote_path are required.")
            local = os.path.realpath(local)
            if denied := (get_read_block_error if upload else get_write_denied_error)(local):
                raise store.EnvError(denied)
            for env in envs:
                if blocked := _guard(shlex.join(["scp", "-r", *((local, f"{env['name']}:{remote}") if upload else
                                                                (f"{env['name']}:{remote}", local))]), [env]):
                    return json.dumps({"error": blocked, "status": "blocked"}, ensure_ascii=False)
            jobs = [(e, runner.scp_argv(e, upload=upload, local=local, remote=remote)) for e in envs]
            return _reply(runner.run_all(jobs, MAX_TIMEOUT), ctx.redact_text)
        except Exception as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

    return ssh_exec, ssh_copy
