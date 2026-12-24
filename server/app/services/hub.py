"""Live WebSockets. Messages are only nudges ("something changed"); the data itself is always
fetched over the authenticated HTTP API, so a dropped message costs a delay, never a lost command."""
import asyncio

from fastapi import WebSocket


class Hub:
    def __init__(self):
        self.loop: asyncio.AbstractEventLoop | None = None
        self.agents: dict[str, WebSocket] = {}
        self.admins: set[WebSocket] = set()

    def _run(self, coro):
        if self.loop and self.loop.is_running():
            asyncio.run_coroutine_threadsafe(coro, self.loop)
        else:
            coro.close()

    async def _send(self, ws: WebSocket, msg: dict):
        try:
            await ws.send_json(msg)
        except Exception:  # the socket is gone; its own handler removes it
            pass

    def wake(self, device_id: str):
        ws = self.agents.get(device_id)
        if ws:
            self._run(self._send(ws, {"type": "wake"}))

    def wake_all(self):
        for device_id in list(self.agents):
            self.wake(device_id)

    def kick(self, device_id: str):
        ws = self.agents.get(device_id)
        if ws:
            self._run(ws.close(4403))

    def publish(self, topic: str):
        for ws in list(self.admins):
            self._run(self._send(ws, {"topic": topic}))


hub = Hub()
