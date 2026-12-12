"""Test SSH server on 127.0.0.1: two ports, each with its own password. uv run --with asyncssh server.py"""
import asyncio, sys
import asyncssh

class Server(asyncssh.SSHServer):
    def __init__(self, password): self.password = password
    def begin_auth(self, username): return True
    def password_auth_supported(self): return True
    def validate_password(self, username, password): return password == self.password

ALLOWED = ("echo ", "pwd", "sleep ", "cd ", "true")  # runs on this Mac: harmless commands only

async def run(process):
    if not (process.command or "true").startswith(ALLOWED):
        process.stderr.write("command not allowed by the test server"); process.exit(126); return
    child = await asyncio.create_subprocess_shell(process.command or "true", stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await child.communicate()
    process.stdout.write(out.decode()); process.stderr.write(err.decode()); process.exit(child.returncode)

async def main():
    for port, password in ((2201, "pässw0rd 'one' $x"), (2202, "two")):
        await asyncssh.create_server(lambda p=password: Server(p), "127.0.0.1", port, process_factory=run,
            server_host_keys=[asyncssh.generate_private_key("ssh-ed25519")], sftp_factory=True)
    print("ready", flush=True)
    await asyncio.Event().wait()
asyncio.run(main())
