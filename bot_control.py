"""Local extension controls for a running Discord bot."""
import argparse
import asyncio
import inspect
import json
import logging
import os
from pathlib import Path
import socket
import stat

ACTIONS = ("status", "load", "reload", "unload")
logger = logging.getLogger(__name__)


class BotControl:
    def __init__(self, bot, path, *, extensions, reload_helpers=None):
        self.bot = bot
        self.extensions = dict(extensions)
        self.reload_helpers = dict(reload_helpers or {})
        if self.extensions.keys() & self.reload_helpers.keys():
            raise ValueError("Extension and reload helper aliases must be distinct")
        self.path = Path(path).expanduser()
        self.lock = asyncio.Lock()
        self.server = None
        self.bound_file = None

    async def start(self):
        if not self.path.is_absolute():
            raise ValueError("The control socket path must be absolute")
        parent = self.path.parent
        parent.mkdir(mode=0o700, exist_ok=True)
        directory = parent.lstat()
        if not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.getuid() or directory.st_mode & 0o077:
            raise PermissionError("The control socket directory must belong to the bot user and have mode 0700")

        # Bind ourselves so that a second bot cannot replace an existing listener.
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            listener.bind(str(self.path))
            self.bound_file = self.path.lstat()
            self.path.chmod(0o600)
            self.server = await asyncio.start_unix_server(self.handle, sock=listener, limit=1024)
        except BaseException:
            listener.close()
            self.remove_socket()
            raise

    def remove_socket(self):
        if self.bound_file is None:
            return
        try:
            if os.path.samestat(self.bound_file, self.path.lstat()):
                self.path.unlink()
        except FileNotFoundError:
            pass
        self.bound_file = None

    async def close(self):
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()
        self.remove_socket()

    async def execute(self, request):
        if not isinstance(request, dict) or set(request) != {"action", "targets"}:
            return {"ok": False, "error": "Expected action and targets"}
        action = request["action"]
        targets = request["targets"]
        if action not in ACTIONS or not isinstance(targets, list) or any(not isinstance(t, str) for t in targets):
            return {"ok": False, "error": "Invalid action or targets"}
        if action == "status":
            if targets:
                return {"ok": False, "error": "status takes no targets"}
            return {"ok": True, "loaded": [
                alias for alias, extension in self.extensions.items() if extension in self.bot.extensions
            ]}

        allowed = tuple(self.extensions) + (tuple(self.reload_helpers) if action == "reload" else ())
        if not targets or len(targets) != len(set(targets)) or any(name not in allowed for name in targets):
            return {"ok": False, "error": f"{action} requires distinct targets from: {', '.join(allowed)}"}
        change = {"load": self.bot.load_extension, "reload": self.bot.reload_extension,
                  "unload": self.bot.unload_extension}[action]
        completed = []
        async with self.lock:
            for name in targets:
                try:
                    if name in self.reload_helpers:
                        result = self.reload_helpers[name]()
                        if inspect.isawaitable(result):
                            await result
                    else:
                        await change(self.extensions[name])
                except Exception as exc:
                    logger.exception("Control request failed for %s %s", action, name)
                    return {"ok": False, "completed": completed, "target": name, "error": type(exc).__name__}
                completed.append(name)
        return {"ok": True, "completed": completed}

    async def handle(self, reader, writer):
        try:
            try:
                line = await asyncio.wait_for(reader.readline(), timeout=5)
                response = await self.execute(json.loads(line))
            except (ValueError, TimeoutError):
                response = {"ok": False, "error": "Expected one JSON request under 1 KiB"}
            writer.write(json.dumps(response).encode() + b"\n")
            await writer.drain()
        except ConnectionError:
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass


async def send_request(path, action, targets):
    reader, writer = await asyncio.open_unix_connection(str(Path(path).expanduser()))
    try:
        writer.write(json.dumps({"action": action, "targets": targets}).encode() + b"\n")
        await writer.drain()
        return json.loads(await asyncio.wait_for(reader.readline(), timeout=60))
    finally:
        writer.close()
        await writer.wait_closed()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", required=True, help="path to the bot’s control socket")
    parser.add_argument("action", choices=ACTIONS)
    parser.add_argument("targets", nargs="*")
    args = parser.parse_args()
    try:
        result = asyncio.run(send_request(args.socket, args.action, args.targets))
    except (OSError, TimeoutError, ValueError) as exc:
        parser.exit(1, f"Bot control request failed: {exc}\n")
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
