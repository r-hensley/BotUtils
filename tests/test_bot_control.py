import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

from cogs.utils.BotUtils.bot_control import BotControl, send_request


@unittest.skipUnless(os.name == "posix", "Unix socket control requires a POSIX host")
class BotControlTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / "control.sock"
        self.bot = SimpleNamespace(
            extensions={"cogs.example": object()},
            load_extension=AsyncMock(),
            reload_extension=AsyncMock(),
            unload_extension=AsyncMock(),
        )
        self.extensions = {"example": "cogs.example", "status_panel": "plugins.status"}
        self.refresh = Mock()
        self.control = BotControl(self.bot, self.path, extensions=self.extensions,
                                  reload_helpers={"refresh": self.refresh})
        await self.control.start()
        self.addAsyncCleanup(self.control.close)

    async def test_sdk_operations_through_private_socket(self):
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(await send_request(self.path, "status", []), {"ok": True, "loaded": ["example"]})
        for action in ("load", "reload", "unload"):
            self.assertEqual(await send_request(self.path, action, ["status_panel"]),
                             {"ok": True, "completed": ["status_panel"]})
            getattr(self.bot, f"{action}_extension").assert_awaited_once_with("plugins.status")
        await self.control.close()
        self.assertFalse(self.path.exists())

    async def test_configured_helper_is_only_available_for_reload(self):
        result = await send_request(self.path, "load", ["refresh"])
        self.assertFalse(result["ok"])
        self.refresh.assert_not_called()
        self.assertEqual(await send_request(self.path, "reload", ["refresh"]),
                         {"ok": True, "completed": ["refresh"]})
        self.refresh.assert_called_once_with()

    async def test_invalid_batch_cannot_partially_reload(self):
        result = await send_request(self.path, "reload", ["example", "os"])
        self.assertFalse(result["ok"])
        self.bot.reload_extension.assert_not_awaited()

    async def test_second_listener_cannot_take_over_socket(self):
        other = BotControl(self.bot, self.path, extensions=self.extensions)
        with self.assertRaises(OSError):
            await other.start()
        self.assertTrue((await send_request(self.path, "status", []))["ok"])

    async def test_rejects_shared_socket_directory(self):
        other_dir = self.path.parent / "shared"
        other_dir.mkdir(mode=0o755)
        other = BotControl(self.bot, other_dir / "control.sock", extensions=self.extensions)
        with self.assertRaises(PermissionError):
            await other.start()
