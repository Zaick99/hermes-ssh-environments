<div align="center">

<img src="assets/readme/hero.svg" width="100%" alt="SSH Environments, a Hermes Agent plugin that attaches saved SSH servers to a conversation">

# SSH Environments: SSH servers for Hermes Agent

**A [Hermes Agent](https://github.com/NousResearch/hermes-agent) plugin that saves SSH servers and attaches them to a conversation.**<br>
Tick one or ten, then ask: the agent runs commands and copies files there.

<a href="LICENSE"><img src="assets/readme/badge-license.svg" height="28" alt="MIT license"></a>
<a href="https://github.com/NousResearch/hermes-agent"><img src="assets/readme/badge-hermes.svg" height="28" alt="Hermes Agent 0.22.5 or later"></a>
<a href="#security"><img src="assets/readme/badge-macos.svg" height="28" alt="macOS Keychain"></a>

<a href="#install"><img src="assets/readme/badge-install.svg" height="28" alt="Install"></a>
<a href="#use-it"><img src="assets/readme/badge-use.svg" height="28" alt="Use it"></a>
<a href="#security"><img src="assets/readme/badge-security.svg" height="28" alt="Security"></a>

<br>

<img src="assets/readme/card-button.svg" width="49%" alt="One button, many servers: an SSH button next to the message box, with a checkbox per server">
<img src="assets/readme/card-keychain.svg" width="49%" alt="Passwords in the Keychain: stored by macOS, never in a file and never sent to the model">
<img src="assets/readme/card-scope.svg" width="49%" alt="Only what you attach: the agent sees only the servers of this conversation, subagents too">
<img src="assets/readme/card-approvals.svg" width="49%" alt="Same approval rules: every remote command goes through the Hermes terminal approvals">
<img src="assets/readme/card-files.svg" width="49%" alt="Commands and files: runs commands and copies files with ssh and scp, on one server or all">
<img src="assets/readme/card-cli.svg" width="49%" alt="Chat and terminal: /ssh in the chat, hermes ssh-environments in the shell">

<img src="assets/readme/pond.svg" width="100%" alt="">

</div>

## Install

You need macOS and Hermes Agent 0.22.5 or later (tested with 0.23.5), with `plugins.isolation: in_process`, the default.

```bash
hermes plugins install Zaick99/hermes-ssh-environments --enable
hermes gateway restart
```

Hermes scans the plugin and shows a security report with a `caution` verdict before asking whether to go on. That is expected: the plugin starts
`ssh`, `scp` and the macOS `security` tool. Read the report and the code before you accept. If the restart reports a live session, let it finish and run it again.

For the button in the desktop app: **Capabilities → Plugins**, **Rescan**, search `SSH Environments` and turn on **Desktop**.

## Add a server

**In the app**: press **SSH** next to the message box, then **New environment**, fill in address, user and password, and press **Save and test**.
You can paste `user@server:port` into the address field.

**In the terminal**: `hermes ssh-environments add`. The password is asked for without being shown; leave it empty to sign in with a key.

Never type a password in the chat.

## Use it

Press **SSH** in a conversation, tick the servers, and ask as usual: *"Check the free disk space on all servers."*

| In the chat | In the terminal | What it does |
|---|---|---|
| `/ssh` | `hermes ssh-environments list` | Lists the environments; in the chat `[x]` marks the attached ones |
| `/ssh add <name> [name...]` | `hermes ssh-environments add` | Attaches servers to the conversation · adds a new one |
| `/ssh remove <name> [name...]` | `hermes ssh-environments delete <name>` | Detaches them · deletes one and its password |
| `/ssh test <name>` | `hermes ssh-environments test <name>` | Tests the sign-in |

## Security

Read this before you save the password of an important server.

- **At rest** the macOS Keychain encrypts the passwords. The plugin's own file holds only names, addresses, ports, users, key paths and folders.
- **While you are logged in, any program running as your user can read them** without a prompt, an agent with terminal access included.
  The plugin never sends a password to the model, but it cannot stop an agent from looking one up.
- For important servers, prefer a key with a passphrase loaded in `ssh-agent`, and a user other than `root`.
- A new server's host key is accepted on first connection; if it changes later, the connection is refused.
- **Permanent approvals ("always") in Hermes apply to SSH commands too.** Review `command_allowlist` in `~/.hermes/config.yaml`.

## Questions

**Does it work on Linux or Windows?** Not yet: passwords live in the macOS Keychain.

**Does `cd` carry over between commands?** No. Each command starts a new shell, so `cd` and `export` do not stick. Use `nohup` or `tmux` for long jobs; a command runs for at most 10 minutes.

**Keys with a passphrase?** Yes, once they are loaded in `ssh-agent`.

**Will a Hermes update break it?** It might: the plugin uses two internal Hermes modules, `tools.approval` and `tools.interrupt`.

## Update and uninstall

```bash
hermes plugins update ssh-environments     # then restart the gateway
```

To uninstall, delete your environments first, so their passwords leave the Keychain, then remove the plugin:

```bash
hermes ssh-environments delete <name>
hermes plugins remove ssh-environments
```

## Development

`tests/server.py` starts two local SSH servers that accept only a few harmless commands; `tests/check.py` runs the end-to-end checks against them.

```bash
uv run --no-project --with asyncssh tests/server.py
```

Run `tests/check.py` in another terminal with the Python environment Hermes uses, and set `HERMES_AGENT_DIR` if Hermes is not in `~/.hermes/hermes-agent`.
The checks create temporary Keychain items and delete them at the end.

## License

[MIT](LICENSE). Hermes Agent belongs to [Nous Research](https://github.com/NousResearch/hermes-agent).

<div align="center">

<br>

<a href="https://github.com/Zaick99/hermes-ssh-environments"><img src="assets/readme/finale.svg" width="100%" alt="Take the duck home. If it saved you a few logins, leave it a star."></a>

</div>
