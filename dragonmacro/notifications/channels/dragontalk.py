"""DragonTalk notification adapter (Webhook, Rede Dragon Central Pairing, and Direct REST API)."""

from __future__ import annotations

import base64
import json
import os
import secrets
from typing import Any
from urllib.parse import quote, urlparse

import httpx

from dragonmacro.notifications.models import NotificationEvent


def _validate_base_url(url: str) -> str:
    clean = str(url or "").strip().rstrip("/")
    if not clean:
        raise ValueError("URL do DragonTalk não configurada.")
    parsed = urlparse(clean)
    if parsed.scheme == "https" and parsed.netloc:
        return clean
    if parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost"):
        return clean
    raise ValueError("URL do DragonTalk deve usar HTTPS (ou localhost para testes locais).")


class DragonTalkChannel:
    """Delivers DragonMacro alerts & screenshots directly to DragonTalk."""

    name = "dragontalk"

    # ------------------------------------------------------------------
    # Mode 2: Rede Dragon Central Pairing helpers
    # ------------------------------------------------------------------
    @staticmethod
    def ensure_device_token(existing: str = "") -> str:
        clean = str(existing or "").strip().lower()
        if len(clean) == 64 and all(c in "0123456789abcdef" for c in clean):
            return clean
        return secrets.token_hex(32)

    def pair_start(
        self,
        *,
        central_url: str,
        device_token: str,
        device_label: str = "",
        command_prefix: str = "Dragon",
        bot_username: str = "Dragon_Alertas",
        timeout: float = 12.0,
    ) -> dict[str, Any]:
        base = _validate_base_url(central_url)
        tok = self.ensure_device_token(device_token)
        label = (device_label or os.environ.get("COMPUTERNAME") or "PC-DragonMacro")[:50]
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(
                f"{base}/v1/pair/start",
                headers={"Authorization": f"Bearer {tok}"},
                json={"deviceLabel": label},
            )
        body = resp.json() if resp.content else {}
        if resp.status_code not in (200, 201):
            raise RuntimeError(body.get("error") or f"Central retornou HTTP {resp.status_code}")
        code = str(body.get("code", "")).strip()
        srv_bot = str(body.get("botUsername") or body.get("bot_username") or bot_username or "Dragon_Alertas").strip()
        srv_cmd = str(body.get("command") or "").strip()
        dm_url = str(body.get("dmUrl") or body.get("dm_url") or "").strip()
        prefix = (command_prefix or "Dragon").strip() or "Dragon"
        command = srv_cmd or (f"{prefix} {code}" if code else "")
        return {
            "ok": True,
            "device_token": tok,
            "code": code,
            "expires_in_s": body.get("expiresInSeconds", 900),
            "command": command,
            "bot_username": srv_bot,
            "dm_url": dm_url,
            "raw": body,
        }

    def pair_status(
        self,
        *,
        central_url: str,
        device_token: str,
        timeout: float = 10.0,
    ) -> dict[str, Any]:
        base = _validate_base_url(central_url)
        tok = str(device_token or "").strip()
        if not tok:
            return {"ok": False, "paired": False, "status": "not_paired"}
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(
                f"{base}/v1/pair/status",
                headers={"Authorization": f"Bearer {tok}"},
            )
        body = resp.json() if resp.content else {}
        if resp.status_code not in (200, 201):
            raise RuntimeError(body.get("error") or f"Central status HTTP {resp.status_code}")
        status = str(body.get("status") or ("linked" if body.get("paired") else "waiting")).strip()
        paired = bool(body.get("paired") or status.lower() in ("linked", "paired", "connected", "active"))
        return {"ok": True, **body, "status": status, "paired": paired}

    def pair_revoke(
        self,
        *,
        central_url: str,
        device_token: str,
        timeout: float = 10.0,
    ) -> dict[str, Any]:
        base = _validate_base_url(central_url)
        tok = str(device_token or "").strip()
        if not tok:
            return {"ok": True, "revoked": True}
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(
                f"{base}/v1/device/revoke",
                headers={"Authorization": f"Bearer {tok}"},
                json={},
            )
        if resp.status_code not in (200, 204):
            body = resp.json() if resp.content else {}
            raise RuntimeError(body.get("error") or f"Revogação HTTP {resp.status_code}")
        return {"ok": True, "revoked": True}

    # ------------------------------------------------------------------
    # Unified send across all 3 DragonTalk modes
    # ------------------------------------------------------------------
    def send(
        self,
        event: NotificationEvent,
        *,
        mode: str = "webhook",
        webhook_url: str = "",
        central_url: str = "",
        device_token: str = "",
        base_url: str = "",
        username: str = "",
        password: str = "",
        server_name: str = "Dragon | Alertas",
        channel_name: str = "general",
        delivery_target: str = "channel",
        dm_conversation_id: str = "",
        attach_screenshot: bool = True,
        template: dict[str, Any] | None = None,
        stats: dict[str, Any] | None = None,
        timeout: float = 14.0,
    ) -> dict[str, Any]:
        m = (mode or "webhook").strip().lower()
        footer = event.render_footer(template)
        plain_text = event.to_plain_text(include_footer=footer)

        if m == "webhook":
            return self._send_webhook(
                event,
                webhook_url=webhook_url,
                plain_text=plain_text,
                attach_screenshot=attach_screenshot,
                template=template,
                timeout=timeout,
            )
        if m == "central_pairing":
            return self._send_central_pairing(
                event,
                central_url=central_url,
                device_token=device_token,
                plain_text=plain_text,
                attach_screenshot=attach_screenshot,
                stats=stats,
                timeout=timeout,
            )
        if m == "direct_api":
            return self._send_direct_api(
                event,
                base_url=base_url,
                username=username,
                password=password,
                server_name=server_name,
                channel_name=channel_name,
                delivery_target=delivery_target,
                dm_conversation_id=dm_conversation_id,
                plain_text=plain_text,
                attach_screenshot=attach_screenshot,
                timeout=timeout,
            )
        raise ValueError(f"Modo DragonTalk desconhecido: {mode}")

    @staticmethod
    def _send_webhook(
        event: NotificationEvent,
        *,
        webhook_url: str,
        plain_text: str,
        attach_screenshot: bool,
        template: dict[str, Any] | None,
        timeout: float,
    ) -> dict[str, Any]:
        url = _validate_base_url(webhook_url)
        tpl = template or {}
        payload: dict[str, Any] = {
            "content": plain_text[:3500],
            "embeds": [
                {
                    "title": event.title[:256],
                    "description": event.message[:1500],
                    "fields": [{"name": k, "value": v, "inline": True} for k, v in event.fields[:15]],
                    "footer": {"text": event.render_footer(tpl)},
                }
            ],
            "event": event.to_serializable(),
        }
        if tpl.get("username"):
            payload["username"] = str(tpl["username"])[:80]

        with httpx.Client(timeout=timeout) as client:
            if attach_screenshot and event.screenshot_bytes:
                fname = event.screenshot_name or "screenshot.png"
                mime = "image/jpeg" if fname.lower().endswith((".jpg", ".jpeg")) else "image/png"
                resp = client.post(
                    url,
                    data={"payload_json": json.dumps(payload, ensure_ascii=False)},
                    files={"files[0]": (fname, event.screenshot_bytes, mime)},
                )
            else:
                resp = client.post(url, json=payload)

        if resp.status_code not in (200, 201, 202, 204):
            raise RuntimeError(f"DragonTalk webhook HTTP {resp.status_code}: {resp.text[:180]}")
        return {"ok": True, "mode": "webhook", "status": resp.status_code}

    @staticmethod
    def _send_central_pairing(
        event: NotificationEvent,
        *,
        central_url: str,
        device_token: str,
        plain_text: str,
        attach_screenshot: bool,
        stats: dict[str, Any] | None,
        timeout: float,
    ) -> dict[str, Any]:
        base = _validate_base_url(central_url)
        tok = str(device_token or "").strip()
        if not tok:
            raise ValueError("Dispositivo ainda não pareado com a Central DragonTalk.")

        kind_map = {
            "rare_drop": "rare",
            "stopped": "summary",
        }
        central_kind = kind_map.get(event.kind, event.kind)
        if central_kind not in ("win", "loss", "rare", "disconnect", "stuck", "summary", "test", "capture"):
            central_kind = "test"

        payload: dict[str, Any] = {
            "eventId": event.id,
            "kind": central_kind,
            "text": plain_text[:800],
            "stats": stats or {},
        }
        if attach_screenshot and event.screenshot_bytes:
            fname = event.screenshot_name or "screenshot.png"
            mime = "image/jpeg" if fname.lower().endswith((".jpg", ".jpeg")) else "image/png"
            payload["image"] = {
                "mime": mime,
                "filename": fname,
                "base64": base64.b64encode(event.screenshot_bytes).decode("ascii"),
            }

        with httpx.Client(timeout=timeout) as client:
            resp = client.post(
                f"{base}/v1/events",
                headers={"Authorization": f"Bearer {tok}"},
                json=payload,
            )
        if resp.status_code not in (200, 201, 202):
            err_txt = ""
            try:
                err_txt = str((resp.json() or {}).get("error") or "")
            except Exception:
                err_txt = resp.text[:180]
            low = err_txt.lower()
            if resp.status_code in (401, 403) or any(k in low for k in ("não vinculado", "nao vinculado", "not linked")):
                raise RuntimeError(
                    "Este PC ainda não está vinculado no DragonTalk. Clique em 'Conectar em 1 Clique' "
                    "e envie o código gerado na conversa do bot para concluir o vínculo."
                )
            raise RuntimeError(f"Central DragonTalk HTTP {resp.status_code}: {err_txt or resp.text[:180]}")
        return {"ok": True, "mode": "central_pairing", "status": resp.status_code}

    @staticmethod
    def _send_direct_api(
        event: NotificationEvent,
        *,
        base_url: str,
        username: str,
        password: str,
        server_name: str,
        channel_name: str,
        delivery_target: str,
        dm_conversation_id: str,
        plain_text: str,
        attach_screenshot: bool,
        timeout: float,
    ) -> dict[str, Any]:
        base = _validate_base_url(base_url)
        if not username or not password:
            raise ValueError("Informe usuário e senha da conta de envio no DragonTalk.")
        parsed = urlparse(base)
        origin = f"{parsed.scheme}://{parsed.netloc}"

        with httpx.Client(timeout=timeout) as client:
            login_resp = client.post(
                f"{base}/api/auth/login",
                headers={"Origin": origin},
                json={"emailOrUsername": username, "password": password},
            )
            if login_resp.status_code != 200:
                raise RuntimeError(f"Login DragonTalk recusado (HTTP {login_resp.status_code}).")
            login_json = login_resp.json()
            access_token = (login_json.get("data") or {}).get("accessToken")
            if not access_token:
                raise RuntimeError("DragonTalk não retornou accessToken.")

            auth_headers = {"Authorization": f"Bearer {access_token}", "Origin": origin}
            target = (delivery_target or "channel").strip().lower()

            if target == "dm":
                conv_id = str(dm_conversation_id or "").strip()
                if not conv_id:
                    convs_resp = client.get(f"{base}/api/direct", headers=auth_headers)
                    if convs_resp.status_code == 200:
                        convs = (convs_resp.json() or {}).get("data") or []
                        if convs:
                            conv_id = str(convs[0].get("id", ""))
                if not conv_id:
                    raise ValueError("Informe o ID da conversa DM ou inicie uma conversa no DragonTalk.")

                msg_resp = client.post(
                    f"{base}/api/direct/{quote(conv_id)}/messages",
                    headers=auth_headers,
                    json={"content": plain_text[:3900]},
                )
                if msg_resp.status_code not in (200, 201):
                    raise RuntimeError(f"Envio DM DragonTalk HTTP {msg_resp.status_code}")

                if attach_screenshot and event.screenshot_bytes and len(event.screenshot_bytes) <= 1024 * 1024:
                    fname = event.screenshot_name or "screenshot.png"
                    up_headers = {
                        **auth_headers,
                        "x-file-name": quote(fname),
                        "content-type": "application/octet-stream",
                    }
                    up_resp = client.post(
                        f"{base}/api/files/direct/{quote(conv_id)}",
                        headers=up_headers,
                        content=event.screenshot_bytes,
                    )
                    if up_resp.status_code not in (200, 201):
                        raise RuntimeError(f"Upload anexo DM DragonTalk HTTP {up_resp.status_code}")
                return {"ok": True, "mode": "direct_api", "target": "dm", "conversation_id": conv_id}

            # Channel delivery
            srv_resp = client.get(f"{base}/api/servers", headers=auth_headers)
            if srv_resp.status_code != 200:
                raise RuntimeError(f"Erro ao listar servidores DragonTalk (HTTP {srv_resp.status_code}).")
            servers = (srv_resp.json() or {}).get("data") or []
            server = next((s for s in servers if s.get("name") == server_name), None)
            if not server:
                raise RuntimeError(f"Servidor '{server_name}' não encontrado para esta conta no DragonTalk.")

            ch_resp = client.get(
                f"{base}/api/servers/{quote(str(server['id']))}/channels",
                headers=auth_headers,
            )
            if ch_resp.status_code != 200:
                raise RuntimeError(f"Erro ao listar canais DragonTalk (HTTP {ch_resp.status_code}).")
            channels = (ch_resp.json() or {}).get("data") or []
            channel = next(
                (c for c in channels if c.get("type") == "text" and c.get("name") == channel_name),
                None,
            )
            if not channel:
                raise RuntimeError(f"Canal de texto '#{channel_name}' não encontrado no servidor '{server_name}'.")

            post_resp = client.post(
                f"{base}/api/channels/{quote(str(channel['id']))}/messages",
                headers=auth_headers,
                json={"content": plain_text[:3900]},
            )
            if post_resp.status_code not in (200, 201):
                raise RuntimeError(f"DragonTalk recusou mensagem no canal (HTTP {post_resp.status_code}).")
            return {"ok": True, "mode": "direct_api", "target": "channel", "channel_id": channel["id"]}
