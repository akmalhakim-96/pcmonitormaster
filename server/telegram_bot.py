"""Bot Telegram: hantar alert dan terima butang Proceed/Tolak dari phone cikgu.

Guna long-polling (getUpdates), jadi tidak perlu alamat awam untuk server.
"""
from __future__ import annotations

import asyncio
import html
import logging
from typing import Any, Awaitable, Callable

import httpx

log = logging.getLogger("pcmm.telegram")

CommandHandler = Callable[[str, str], Awaitable[str]]
CallbackHandler = Callable[[str, str], Awaitable[str]]


class TelegramBot:
    def __init__(self, token: str, chat_id: str | int | None):
        self.token = token.strip()
        self.chat_id = str(chat_id).strip() if chat_id else ""
        self.api = f"https://api.telegram.org/bot{self.token}"
        self.on_command: CommandHandler | None = None
        self.on_callback: CallbackHandler | None = None
        self._client = httpx.AsyncClient(timeout=40)
        self._task: asyncio.Task | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.token)

    async def _call(self, method: str, **params: Any) -> Any:
        resp = await self._client.post(f"{self.api}/{method}", json=params)
        data = resp.json()
        if not data.get("ok"):
            raise RuntimeError(f"Telegram {method} gagal: {data.get('description')}")
        return data["result"]

    async def send(self, text: str, buttons: list[list[tuple[str, str]]] | None = None) -> int | None:
        """Hantar mesej HTML ke chat cikgu. Pulangkan message_id."""
        if not (self.enabled and self.chat_id):
            return None
        params: dict[str, Any] = {
            "chat_id": self.chat_id, "text": text, "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if buttons:
            params["reply_markup"] = {
                "inline_keyboard": [
                    [{"text": label, "callback_data": data} for label, data in row]
                    for row in buttons
                ]
            }
        try:
            result = await self._call("sendMessage", **params)
            return result.get("message_id")
        except Exception as exc:  # noqa: BLE001 - alert tidak boleh hentikan server
            log.warning("Gagal hantar Telegram: %s", exc)
            return None

    async def edit(self, message_id: int, text: str) -> None:
        if not (self.enabled and self.chat_id and message_id):
            return
        try:
            await self._call(
                "editMessageText", chat_id=self.chat_id, message_id=message_id,
                text=text, parse_mode="HTML",
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("Gagal edit mesej Telegram: %s", exc)

    def start(self) -> None:
        if self.enabled and self._task is None:
            self._task = asyncio.create_task(self._poll_loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None
        await self._client.aclose()

    async def _poll_loop(self) -> None:
        offset = 0
        while True:
            try:
                updates = await self._call(
                    "getUpdates", offset=offset, timeout=30,
                    allowed_updates=["message", "callback_query"],
                )
                for upd in updates:
                    offset = upd["update_id"] + 1
                    await self._handle(upd)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("Telegram polling ralat: %s", exc)
                await asyncio.sleep(5)

    async def _handle(self, upd: dict[str, Any]) -> None:
        if "callback_query" in upd:
            cq = upd["callback_query"]
            chat = str(cq.get("message", {}).get("chat", {}).get("id", ""))
            answer = "Tidak dibenarkan"
            if chat == self.chat_id and self.on_callback:
                who = cq.get("from", {}).get("first_name", "Telegram")
                answer = await self.on_callback(cq.get("data", ""), who)
            try:
                await self._call("answerCallbackQuery", callback_query_id=cq["id"], text=answer)
            except Exception:  # noqa: BLE001
                pass
            return

        msg = upd.get("message") or {}
        chat = str(msg.get("chat", {}).get("id", ""))
        text = (msg.get("text") or "").strip()
        if not text:
            return
        if not self.chat_id:
            # Belum set chat_id: beritahu cikgu ID chat supaya boleh dimasukkan dalam config.
            await self._call(
                "sendMessage", chat_id=chat,
                text=f"Chat ID anda ialah: {chat}\nMasukkan nombor ini dalam "
                     f"server/config.json (telegram_chat_id) dan mulakan semula server.",
            )
            return
        if chat != self.chat_id:
            return
        if self.on_command:
            reply = await self.on_command(text, msg.get("from", {}).get("first_name", ""))
            if reply:
                await self.send(reply)


def esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""))
