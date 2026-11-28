"""Safe multi-provider WhatsApp notification adapter (CallMeBot, Evolution API/WAHA, Meta Cloud, Central)."""

from __future__ import annotations

import base64
import re
from typing import Any
from urllib.parse import urlparse

import httpx

from dragonmacro.notifications.models import NotificationEvent


def _clean_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", str(phone or ""))
    if len(digits) < 8:
        raise ValueError("Número de WhatsApp inválido (inclua DDI + DDD, ex: 5511999999999).")
    return digits


class WhatsAppChannel:
    name = "whatsapp"

    def send(
        self,
        event: NotificationEvent,
        *,
        provider: str = "callmebot",
        phone: str = "",
        api_key: str = "",
        evolution_base_url: str = "",
        evolution_instance: str = "",
        meta_phone_number_id: str = "",
        central_url: str = "",
        attach_screenshot: bool = True,
        template: dict[str, Any] | None = None,
        timeout: float = 14.0,
        callmebot_url: str = "https://api.callmebot.com/whatsapp.php",
        meta_graph_base: str = "https://graph.facebook.com/v21.0",
    ) -> dict[str, Any]:
        prov = (provider or "callmebot").strip().lower()
        footer = event.render_footer(template)
        plain_text = event.to_plain_text(include_footer=footer)

        with httpx.Client(timeout=timeout) as client:
            if prov == "callmebot":
                clean_p = _clean_phone(phone)
                key = str(api_key or "").strip()
                if not key:
                    raise ValueError("API Key do CallMeBot não configurada.")
                resp = client.get(
                    callmebot_url,
                    params={"phone": clean_p, "text": plain_text[:1500], "apikey": key},
                )
                if resp.status_code not in (200, 201, 202):
                    raise RuntimeError(f"CallMeBot retornou HTTP {resp.status_code}: {resp.text[:160]}")
                return {"ok": True, "provider": prov, "status": resp.status_code}

            if prov == "evolution":
                clean_p = _clean_phone(phone)
                base = str(evolution_base_url or "").strip().rstrip("/")
                inst = str(evolution_instance or "").strip()
                key = str(api_key or "").strip()
                if not base or not inst or not key:
                    raise ValueError("Configure URL, Instância e API Key da Evolution API / WAHA.")
                headers = {"apikey": key, "Content-Type": "application/json"}
                if attach_screenshot and event.screenshot_bytes:
                    b64_img = base64.b64encode(event.screenshot_bytes).decode("ascii")
                    fname = event.screenshot_name or "screenshot.png"
                    mime = "image/jpeg" if fname.lower().endswith((".jpg", ".jpeg")) else "image/png"
                    url = f"{base}/message/sendMedia/{inst}"
                    resp = client.post(
                        url,
                        headers=headers,
                        json={
                            "number": clean_p,
                            "mediatype": "image",
                            "mimetype": mime,
                            "caption": plain_text[:1500],
                            "media": b64_img,
                            "fileName": fname,
                        },
                    )
                else:
                    url = f"{base}/message/sendText/{inst}"
                    resp = client.post(
                        url,
                        headers=headers,
                        json={"number": clean_p, "text": plain_text[:3500]},
                    )
                if resp.status_code not in (200, 201):
                    raise RuntimeError(f"Evolution API retornou HTTP {resp.status_code}: {resp.text[:180]}")
                return {"ok": True, "provider": prov, "status": resp.status_code}

            if prov == "meta_cloud":
                clean_p = _clean_phone(phone)
                pnid = str(meta_phone_number_id or "").strip()
                key = str(api_key or "").strip()
                if not pnid or not key:
                    raise ValueError("Configure Phone Number ID e Token da Meta Cloud API.")
                url = f"{meta_graph_base.rstrip('/')}/{pnid}/messages"
                resp = client.post(
                    url,
                    headers={"Authorization": f"Bearer {key}"},
                    json={
                        "messaging_product": "whatsapp",
                        "to": clean_p,
                        "type": "text",
                        "text": {"preview_url": False, "body": plain_text[:3500]},
                    },
                )
                if resp.status_code not in (200, 201):
                    raise RuntimeError(f"Meta Cloud API retornou HTTP {resp.status_code}: {resp.text[:180]}")
                return {"ok": True, "provider": prov, "status": resp.status_code}

            if prov == "central_webhook":
                url = str(central_url or "").strip()
                parsed = urlparse(url)
                if not url or (
                    parsed.scheme != "https"
                    and not (parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost"))
                ):
                    raise ValueError("URL da Central WhatsApp inválida (use HTTPS).")
                headers = {"Content-Type": "application/json"}
                if api_key:
                    headers["Authorization"] = f"Bearer {api_key.strip()}"
                body: dict[str, Any] = {
                    "event": event.to_serializable(),
                    "text": plain_text,
                    "phone": re.sub(r"\D", "", phone or ""),
                }
                if attach_screenshot and event.screenshot_bytes:
                    body["screenshot_base64"] = base64.b64encode(event.screenshot_bytes).decode("ascii")
                resp = client.post(url, headers=headers, json=body)
                if resp.status_code not in (200, 201, 202, 204):
                    raise RuntimeError(f"Central WhatsApp retornou HTTP {resp.status_code}: {resp.text[:180]}")
                return {"ok": True, "provider": prov, "status": resp.status_code}

        raise ValueError(f"Provedor WhatsApp desconhecido: {provider}")
