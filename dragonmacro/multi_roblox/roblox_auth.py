"""Roblox web authentication helpers: authenticated user info, auth-ticket, and player URI builder."""

from __future__ import annotations

import random
import time
from urllib.parse import quote

import httpx


def fetch_authenticated_user(
    cookie: str,
    *,
    users_api_base: str = "https://users.roblox.com",
    timeout: float = 12.0,
) -> dict[str, str]:
    """Fetch user ID, username, and displayName using a `.ROBLOSECURITY` cookie."""
    clean = str(cookie or "").strip()
    if not clean:
        raise ValueError("Cookie .ROBLOSECURITY vazio.")

    url = f"{users_api_base.rstrip('/')}/v1/users/authenticated"
    with httpx.Client(timeout=timeout) as client:
        resp = client.get(
            url,
            headers={
                "Cookie": f".ROBLOSECURITY={clean}",
                "Accept": "application/json",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            },
        )
    if resp.status_code != 200:
        raise RuntimeError(f"Sessão Roblox recusada ou expirada (HTTP {resp.status_code}).")

    data = resp.json() if resp.content else {}
    uid = data.get("id")
    name = data.get("name")
    if not uid or not name:
        raise RuntimeError("Resposta inválida da API de usuário do Roblox.")

    return {
        "user_id": str(uid),
        "username": str(name),
        "display_name": str(data.get("displayName") or name),
    }


def fetch_auth_ticket(
    cookie: str,
    *,
    auth_api_base: str = "https://auth.roblox.com",
    timeout: float = 12.0,
) -> str:
    """Request an official Roblox Authentication Ticket (handles x-csrf-token challenge)."""
    clean = str(cookie or "").strip()
    if not clean:
        raise ValueError("Cookie .ROBLOSECURITY vazio para gerar Auth Ticket.")

    url = f"{auth_api_base.rstrip('/')}/v1/authentication-ticket"
    headers = {
        "Cookie": f".ROBLOSECURITY={clean}",
        "Referer": "https://www.roblox.com/",
        "Origin": "https://www.roblox.com",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    with httpx.Client(timeout=timeout) as client:
        resp = client.post(url, headers=headers, json={})
        if resp.status_code == 403:
            csrf = resp.headers.get("x-csrf-token") or resp.headers.get("X-CSRF-Token")
            if csrf:
                headers["x-csrf-token"] = csrf
                resp = client.post(url, headers=headers, json={})

    if resp.status_code not in (200, 201):
        raise RuntimeError(f"Falha ao obter Auth Ticket do Roblox (HTTP {resp.status_code}). Refaça o login da conta.")

    ticket = resp.headers.get("rbx-authentication-ticket") or resp.headers.get("Rbx-Authentication-Ticket") or ""
    ticket = ticket.strip()
    if not ticket:
        raise RuntimeError("Roblox não retornou cabeçalho rbx-authentication-ticket.")
    return ticket


def build_authenticated_player_uri(
    auth_ticket: str,
    *,
    place_id: str = "",
    link_code: str = "",
    follow_user_id: str = "",
) -> str:
    """Build `roblox-player:1+...` deep-link URI carrying a single-use account auth ticket."""
    bt = str(random.randint(100_000_000_000, 999_999_999_999))
    now_ms = int(time.time() * 1000)

    if follow_user_id:
        launcher_url = (
            "https://assetgame.roblox.com/game/PlaceLauncher.ashx"
            f"?request=RequestFollowUser&browserTrackerId={bt}&userId={follow_user_id}"
        )
    elif link_code and place_id:
        launcher_url = (
            "https://assetgame.roblox.com/game/PlaceLauncher.ashx"
            f"?request=RequestPrivateGame&browserTrackerId={bt}&placeId={place_id}&linkCode={link_code}"
        )
    elif place_id:
        launcher_url = (
            "https://assetgame.roblox.com/game/PlaceLauncher.ashx"
            f"?request=RequestGame&browserTrackerId={bt}&placeId={place_id}&isPlayTogetherGame=false"
        )
    else:
        raise ValueError("Informe um Place ID ou User ID para abrir o Roblox autenticado.")

    return (
        "roblox-player:1"
        "+launchmode:play"
        f"+gameinfo:{auth_ticket}"
        f"+launchtime:{now_ms}"
        f"+placelauncherurl:{quote(launcher_url, safe='')}"
        f"+browsertrackerid:{bt}"
        "+robloxLocale:pt_br"
        "+gameLocale:pt_br"
    )
