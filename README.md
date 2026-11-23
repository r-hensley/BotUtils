# BotUtils
Shared bot utilities between [Rai](https://github.com/r-hensley/Rai/tree/master) and [DMModbot](https://github.com/r-hensley/DMModbot).

## Local extension controls

`BotControl` lets the bot's OS user manage extensions from a local shell. Each
bot supplies an explicit alias-to-extension map and an optional map of
synchronous reload callbacks. Start it from the bot's `setup_hook` when its
control socket is configured, and close it in the bot's `close` method.

```python
from cogs.utils.BotUtils.bot_control import BotControl

control = BotControl(bot, socket_path, extensions={"reports": "cogs.reports"})
await control.start()
# During bot shutdown:
await control.close()
```

The socket path must be absolute and its parent must be owned by the bot user
with mode `0700`. Use a different socket for each running bot. From a
checkout with BotUtils initialized, run:

```bash
python3 -m cogs.utils.BotUtils.bot_control --socket /path/to/bot/control.sock status
python3 -m cogs.utils.BotUtils.bot_control --socket /path/to/bot/control.sock reload reports
```

The CLI also supports `load` and `unload`. The socket remains local to the host.
