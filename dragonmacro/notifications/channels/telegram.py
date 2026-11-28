"""Telegram Bot API notification adapter + automatic Chat ID detection."""

from __future__ import annotations

import html
from typing import Any

import httpx

from dragonmacro.notifications.models import NotificationEvent


class TelegramChannel:
    name = "telegram"

    def __init__(self, api_base: str = "https://api.telegram.org") -> None:
        self.api_base = api_base.rstrip("/")

    def _bot_url(self, bot_token: str, method: str) -> str:
        tok = str(bot_token or "").strip()
        if not tok:
            raise ValueError("Bot Token do Telegram não configurado.")
        return f"{self.api_base}/bot{tok}/{method}"

    @staticmethod
    def _format_html(event: NotificationEvent, template: dict[str, Any] | None = None) -> str:
        parts = [f"🔔 <b>{html.escape(event.title)}</b>"]
        if event.message:
            parts.append(html.escape(event.message))
        for k, v in event.fields[:15]:
            if k or v:
                parts.append(f"• <b>{html.escape(str(k))}:</b> {html.escape(str(v))}")
        if event.drops:
            parts.append(f"🎁 <b>Drops:</b> {html.escape(', '.join(event.drops))}")
        footer = event.render_footer(template)
        if footer:
            parts.append(f"<i>{html.escape(str(footer))}</i>")
        return "\n".join(parts)[:4000]

    def detect_chat_id(self, bot_token: str, timeout: float = 10.0) -> dict[str, Any]:
        url = self._bot_url(bot_token, "getUpdates")
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(url, params={"limit": 20})
        if resp.status_code != 200:
            raise RuntimeError(f"Telegram getUpdates falhou (HTTP {resp.status_code}).")
        body = resp.json()
        if not body.get("ok"):
            raise RuntimeError(body.get("description", "Erro ao consultar Telegram."))
        chats: list[dict[str, str]] = []
        seen: set[str] = set()
        for upd in reversed(body.get("result", [])):
            msg = upd.get("message") or upd.get("channel_post") or upd.get("edited_message") or {}
            chat = msg.get("chat") or {}
            cid = str(chat.get("id", "")).strip()
            if not cid or cid in seen:
                continue
            seen.add(cid)
            label = (
                chat.get("username")
                or chat.get("title")
                or f"{chat.get('first_name', '')} {chat.get('last_name', '')}".strip()
                or cid
            )
            chats.append({"chat_id": cid, "label": str(label), "type": str(chat.get("type", "private"))})
        if not chats:
            raise RuntimeError(
                "Nenhuma mensagem encontrada ainda. Abra seu bot no Telegram, envie /start e tente detectar novamente."
            )
        return {"ok": True, "chat_id": chats[0]["chat_id"], "label": chats[0]["label"], "candidates": chats}

    def send(
        self,
        event: NotificationEvent,
        *,
        bot_token: str,
        chat_id: str,
        attach_screenshot: bool = True,
        template: dict[str, Any] | None = None,
        timeout: float = 12.0,
    ) -> dict[str, Any]:
        cid = str(chat_id or "").strip()
        if not cid:
            raise ValueError("Chat ID do Telegram não configurado.")
        text_html = self._format_html(event, template=template)

        with httpx.Client(timeout=timeout) as client:
            if attach_screenshot and event.screenshot_bytes:
                url = self._bot_url(bot_token, "sendPhoto")
                fname = event.screenshot_name or "screenshot.png"
                mime = "image/jpeg" if fname.lower().endswith((".jpg", ".jpeg")) else "image/png"
                resp = client.post(
                    url,
                    data={
                        "chat_id": cid,
                        "caption": text_html[:1024],
                        "parse_mode": "HTML",
                    },
                    files={"photo": (fname, event.screenshot_bytes, mime)},
                )
            else:
                url = self._bot_url(bot_token, "sendMessage")
                resp = client.post(
                    url,
                    json={
                        "chat_id": cid,
                        "text": text_html,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": True,
                    },
                )

        if resp.status_code != 200:
            raise RuntimeError(f"Telegram retornou HTTP {resp.status_code}: {resp.text[:180]}")
        data = resp.json()
        if not data.get("ok"):
            raise RuntimeError(f"Telegram recusou envio: {data.get('description', 'erro desconhecido')}")
        return {"ok": True, "status": resp.status_code}
