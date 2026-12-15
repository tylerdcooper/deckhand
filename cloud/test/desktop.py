"""A real Python desktop with a temporary home, talking only to local Miniflare."""
import asyncio
import http.client
import json
import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


async def test():
    from deckhand import app, uffda
    service = sys.argv[1]
    assert urlsplit(service).hostname in ("127.0.0.1", "localhost", "::1")
    uffda.SITE = service.rstrip("/")
    # The simulator serves plain HTTP on a random loopback port.
    with patch.object(http.client, "HTTPSConnection", http.client.HTTPConnection):
        deck = app.App()
        deck.save_screen("desktop", {"screen": "desktop"})
        cloud = uffda.Uffda(deck, 7337)
        print(json.dumps(cloud.start_login()), flush=True)
        callback = json.loads(await asyncio.to_thread(input))
        assert await cloud.callback(**callback)
        assert (await cloud.action("backup"))["ok"]
        deck.delete_screen("desktop")
        assert (await cloud.action("restore"))["ok"]
        assert deck.shown_name() == "desktop"
        assert cloud.summary()["live"]
        task = asyncio.create_task(cloud.run())
        try:
            async with asyncio.timeout(8):
                while not cloud.connected:
                    await asyncio.sleep(0.05)
            print("ready", flush=True)
            await asyncio.to_thread(input)
            assert deck.shown_name() == "from-hub"
            assert not deck.current()[2]
            assert (await cloud.action("logout"))["url"].startswith("https://uffdahub.com/oidc/logout?")
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


with tempfile.TemporaryDirectory() as home:
    os.environ["HOME"] = home
    asyncio.run(test())
