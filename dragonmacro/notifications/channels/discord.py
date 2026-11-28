"""Discord Webhook adapter supporting rich embeds, user pings, and screenshots."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlparse

import httpx

from dragonmacro.notifications.models import NotificationEvent


def _parse_hex_color(hex_color: str, default: int = 0x8B5CF6) -> int:
    raw = str(hex_color or "").strip().lstrip("#")
    try:
        return int(raw, 16)
    except Exception:
        return default


def _validate_webhook_url(url: str) -> str:
    clean = str(url or "").strip()
    if not clean:
        raise ValueError("URL do webhook do Discord não configurada.")
    parsed = urlparse(clean)
    if parsed.scheme == "https" and parsed.netloc:
        return clean
    if parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost"):
        return clean
    raise ValueError("URL do webhook do Discord inválida (use HTTPS).")


class DiscordChannel:
    name = "discord"

    def send(
        self,
        event: NotificationEvent,
        *,
        webhook_url: str,
        user_id: str = "",
        ping_user: bool = False,
        attach_screenshot: bool = True,
        template: dict[str, Any] | None = None,
        timeout: float = 12.0,
    ) -> dict[str, Any]:
        url = _validate_webhook_url(webhook_url)
        tpl = template or {}
        color = _parse_hex_color(str(tpl.get("color", "#8b5cf6")))
        if event.kind == "loss":
            color = 0xF87171
        elif event.kind == "win":
            color = 0x34D399
        elif event.kind == "rare_drop":
            color = 0xFBBF24

        embed: dict[str, Any] = {
            "title": event.title[:256],
            "description": event.message[:2000],
            "color": color,
            "fields": [
                {"name": str(k)[:120] or "Info", "value": str(v)[:500] or "-", "inline": True}
                for k, v in event.fields[:15]
            ],
            "footer": {"text": event.render_footer(tpl)},
        }
        if event.drops:
            embed["fields"].append({"name": "Drops", "value": ", ".join(event.drops)[:500], "inline": False})

        payload: dict[str, Any] = {
            "embeds": [embed],
        }
        if tpl.get("username"):
            payload["username"] = str(tpl["username"])[:80]
        if tpl.get("avatar_url"):
            payload["avatar_url"] = str(tpl["avatar_url"])[:400]

        clean_uid = "".join(c for c in str(user_id or "") if c.isdigit())
        if (ping_user or event.ping) and clean_uid:
            payload["content"] = f"<@{clean_uid}>"

        with httpx.Client(timeout=timeout) as client:
            if attach_screenshot and event.screenshot_bytes:
                fname = event.screenshot_name or "screenshot.png"
                embed["image"] = {"url": f"attachment://{fname}"}
                mime = "image/jpeg" if fname.lower().endswith((".jpg", ".jpeg")) else "image/png"
                resp = client.post(
                    url,
                    data={"payload_json": json.dumps(payload, ensure_ascii=False)},
                    files={"files[0]": (fname, event.screenshot_bytes, mime)},
                )
            else:
                resp = client.post(url, json=payload)

        if resp.status_code not in (200, 201, 204):
            raise RuntimeError(f"Discord retornou HTTP {resp.status_code}: {resp.text[:180]}")
        return {"ok": True, "status": resp.status_code}
