<p align="center">
  <img src="assets/icon.svg" alt="SSH Environments icon: a terminal prompt with a small wing and a status light" width="88" height="88">
</p>

<h1 align="center">SSH Environments for Hermes Agent</h1>

A [Hermes Agent](https://github.com/NousResearch/hermes-agent) plugin that lets you save SSH servers, with a **password** or a key, and attach **one or more of them** to a conversation. The agent then runs commands and copies files on the attached servers.

- An **SSH** button next to the message box in the desktop app, with a checkbox per server.
- Passwords are stored in the macOS Keychain, never in a file.
- The agent can only use the servers attached to the current conversation. Its subagents inherit them.
- Commands go through the same approval rules as the Hermes terminal.

## Requirements

- macOS (the plugin uses the macOS Keychain)
- Hermes Agent 0.22.5 or later. Tested with 0.23.5.
- `plugins.isolation: in_process`, which is the default. With `host` the plugin refuses to run commands.

## Install

1. Install and enable the plugin:

   ```bash
   hermes plugins install Zaick99/hermes-ssh-environments --enable
   ```

   Run it in a terminal. Hermes scans community plugins, shows you a security report with a `caution` verdict, and asks whether to go on. The verdict is expected: the plugin starts `ssh`, `scp` and the macOS `security` tool, and shows `~/.ssh/id_ed25519` as an example key path. Read the report and the code before you accept.

2. Restart the gateway:

   ```bash
   hermes gateway restart
   ```

   If it reports a live session, let that session finish and run the command again.

3. Turn on the button in the desktop app:
   1. Open **Capabilities → Plugins**.
   2. Press **Rescan** and search for `SSH Environments`.
   3. Turn on the **Desktop** switch.

Skip step 3 if you only use Hermes in the terminal.

## Add a server

**In the app:** press **SSH** next to the message box, then **New environment**. Fill in the address, user and password, and press **Save and test**. You can paste `user@server:port` into the address field.

**In the terminal:**

```bash
hermes ssh-environments add
```

The password is asked for without being shown. Leave it empty to sign in with an SSH key.

Never type a password in the chat.

## Use it

Press **SSH** in a conversation and tick the servers you want. Then ask as usual, for example: *"Check the free disk space on all servers."*

| In the chat | What it does |
|---|---|
| `/ssh` | Lists the environments; `[x]` marks the attached ones |
| `/ssh add <name> [name...]` | Attaches servers to the conversation |
| `/ssh remove <name> [name...]` | Detaches them |
| `/ssh test <name>` | Tests the sign-in |

| In the terminal | What it does |
|---|---|
| `hermes ssh-environments list` | Lists the environments |
| `hermes ssh-environments add` | Adds one |
| `hermes ssh-environments test <name>` | Tests the sign-in |
| `hermes ssh-environments delete <name>` | Deletes one and its password |

## Security

Read this before you save the password of an important server.

- **At rest,** passwords are encrypted by the macOS Keychain. The plugin's own file holds only names, addresses, ports, users, key paths and folders.
- **While you are logged in, any program running as your user can read them** without a prompt, because they are saved with the system `security` tool. That includes an agent with terminal access. The plugin never sends a password to the model, but it cannot stop an agent from looking one up.
- For important servers, prefer a key with a passphrase loaded in `ssh-agent`, and a user other than `root`.
- The host key of a new server is accepted on the first connection. If it changes later, the connection is refused.
- **Permanent approvals ("always") in Hermes also apply to SSH commands.** Review `command_allowlist` in `~/.hermes/config.yaml`.

## Update

```bash
hermes plugins update ssh-environments
```

Hermes scans the new version and asks again. Then restart the gateway.

## Uninstall

Delete your environments first, so that their passwords leave the Keychain:

```bash
hermes ssh-environments delete <name>
```

Then remove the plugin:

```bash
hermes plugins remove ssh-environments
```

## Known limits

- macOS only.
- Each command starts a new shell: `cd` and `export` do not carry over. Use `nohup` or `tmux` for long jobs.
- A command runs for at most 10 minutes.
- Keys with a passphrase must already be loaded in `ssh-agent`.
- The plugin uses two internal Hermes modules (`tools.approval` and `tools.interrupt`), so a Hermes update may break it.

## Development

`tests/server.py` starts two local SSH servers that accept only a few harmless commands. `tests/check.py` runs the end-to-end checks against them.

```bash
uv run --no-project --with asyncssh tests/server.py
```

Run `tests/check.py` in another terminal with the Python environment that Hermes uses. Set `HERMES_AGENT_DIR` if Hermes is not in `~/.hermes/hermes-agent`. The checks create temporary Keychain items and delete them at the end.

## License

[MIT](LICENSE)
