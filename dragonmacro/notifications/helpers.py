"""Smart clipboard extractors and credential discovery helpers for DragonTalk, Discord, Telegram & WhatsApp."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote, urlparse

import httpx

_DISCORD_WEBHOOK_RE = re.compile(
    r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\d{10,25}/[A-Za-z0-9._-]{20,}",
    re.IGNORECASE,
)
_LOCAL_WEBHOOK_RE = re.compile(
    r"http://(?:127\.0\.0\.1|localhost):\d{2,5}/[^\s\"'<>]+",
    re.IGNORECASE,
)
_DISCORD_UID_RE = re.compile(r"(?:<@!?)?(\d{17,20})(?:>)?")
_TELEGRAM_TOKEN_RE = re.compile(r"\b(\d{7,12}:[A-Za-z0-9_-]{25,})\b")
_CALLMEBOT_KEY_RE = re.compile(
    r"(?:apikey|api\s*key)\s*(?:is|:|=)\s*([A-Za-z0-9_-]{4,32})",
    re.IGNORECASE,
)
_HTTPS_URL_RE = re.compile(r"https://[^\s\"'<>]+", re.IGNORECASE)


def extract_discord_webhook(text: str) -> str:
    raw = str(text or "").strip()
    m = _DISCORD_WEBHOOK_RE.search(raw) or _LOCAL_WEBHOOK_RE.search(raw)
    if not m:
        raise ValueError(
            "Nenhum Webhook do Discord encontrado na área de transferência. Copie a URL completa do Discord primeiro."
        )
    return m.group(0).rstrip(".,;)")


def extract_discord_user_id(text: str) -> str:
    raw = str(text or "").strip()
    m = _DISCORD_UID_RE.search(raw)
    if not m:
        raise ValueError(
            "Nenhum ID de usuário Discord (17–20 dígitos) encontrado na área de transferência."
        )
    return m.group(1)


def extract_telegram_token(text: str) -> str:
    raw = str(text or "").strip()
    m = _TELEGRAM_TOKEN_RE.search(raw)
    if not m:
        raise ValueError(
            "Nenhum token de bot Telegram encontrado no texto copiado. Copie a mensagem do @BotFather e tente novamente."
        )
    return m.group(1)


def extract_callmebot_apikey(text: str) -> str:
    raw = str(text or "").strip()
    m = _CALLMEBOT_KEY_RE.search(raw)
    if m:
        return m.group(1)
    # Fallback: single clean numeric/alphanumeric token copied directly
    clean = re.sub(r"\s+", "", raw)
    if re.fullmatch(r"[A-Za-z0-9_-]{4,32}", clean):
        return clean
    raise ValueError(
        "Nenhuma API Key do CallMeBot encontrada. Copie a resposta do bot ('Your APIKEY is ...') e tente novamente."
    )


def extract_https_url(text: str) -> str:
    raw = str(text or "").strip()
    m = _HTTPS_URL_RE.search(raw) or _LOCAL_WEBHOOK_RE.search(raw)
    if not m:
        raise ValueError("Nenhuma URL HTTPS válida encontrada na área de transferência.")
    return m.group(0).rstrip(".,;)")


def fetch_telegram_bot_info(
    bot_token: str,
    *,
    api_base: str = "https://api.telegram.org",
    timeout: float = 10.0,
) -> dict[str, str]:
    tok = str(bot_token or "").strip()
    if not tok:
        raise ValueError("Informe o Token do bot Telegram primeiro.")
    url = f"{api_base.rstrip('/')}/bot{tok}/getMe"
    with httpx.Client(timeout=timeout) as client:
        resp = client.get(url)
    if resp.status_code != 200:
        raise RuntimeError(f"Telegram getMe retornou HTTP {resp.status_code}.")
    data = resp.json() if resp.content else {}
    if not data.get("ok") or not isinstance(data.get("result"), dict):
        raise RuntimeError(data.get("description") or "Token Telegram inválido.")
    res = data["result"]
    username = str(res.get("username") or "").strip()
    first_name = str(res.get("first_name") or username).strip()
    start_url = f"https://t.me/{username}?start=dragonmacro" if username else "https://t.me/"
    return {
        "username": username,
        "first_name": first_name,
        "start_url": start_url,
    }


def discover_dragontalk_targets(
    *,
    base_url: str,
    username: str,
    password: str,
    timeout: float = 12.0,
) -> dict[str, Any]:
    """Sign in to DragonTalk REST API and list accessible servers, text channels, and DM conversations."""
    base = str(base_url or "").strip().rstrip("/")
    if not base:
        raise ValueError("Informe a URL base do DragonTalk.")
    parsed = urlparse(base)
    if parsed.scheme != "https" and not (
        parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost")
    ):
        raise ValueError("URL do DragonTalk deve usar HTTPS (ou localhost para testes).")
    if not username or not password:
        raise ValueError("Salve o usuário e a senha da conta bot do DragonTalk primeiro.")

    origin = f"{parsed.scheme}://{parsed.netloc}"
    with httpx.Client(timeout=timeout) as client:
        login = client.post(
            f"{base}/api/auth/login",
            headers={"Origin": origin},
            json={"emailOrUsername": username, "password": password},
        )
        if login.status_code != 200:
            raise RuntimeError(f"Login no DragonTalk recusado (HTTP {login.status_code}).")
        token = ((login.json() or {}).get("data") or {}).get("accessToken")
        if not token:
            raise RuntimeError("DragonTalk não retornou accessToken.")

        auth_headers = {"Authorization": f"Bearer {token}", "Origin": origin}
        srv_resp = client.get(f"{base}/api/servers", headers=auth_headers)
        servers_out: list[dict[str, Any]] = []
        if srv_resp.status_code == 200:
            for srv in (srv_resp.json() or {}).get("data") or []:
                sid = str(srv.get("id", ""))
                sname = str(srv.get("name", ""))
                channels_out: list[dict[str, str]] = []
                if sid:
                    ch_resp = client.get(f"{base}/api/servers/{quote(sid)}/channels", headers=auth_headers)
                    if ch_resp.status_code == 200:
                        for ch in (ch_resp.json() or {}).get("data") or []:
                            if ch.get("type") == "text":
                                channels_out.append({"id": str(ch.get("id", "")), "name": str(ch.get("name", ""))})
                servers_out.append({"id": sid, "name": sname, "channels": channels_out})

        dms_out: list[dict[str, str]] = []
        dm_resp = client.get(f"{base}/api/direct", headers=auth_headers)
        if dm_resp.status_code == 200:
            for dm in (dm_resp.json() or {}).get("data") or []:
                dms_out.append(
                    {
                        "id": str(dm.get("id", "")),
                        "username": str(dm.get("username") or dm.get("peerId") or dm.get("id") or ""),
                    }
                )

    return {"servers": servers_out, "dms": dms_out}
