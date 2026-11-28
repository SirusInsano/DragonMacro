"""Roblox launch URI builder, private server parser, and Player binary detector."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import parse_qs, urlparse

from dragonmacro.multi_roblox.roblox_auth import (
    build_authenticated_player_uri,
    fetch_auth_ticket,
)


@dataclass(slots=True)
class ParsedRobloxTarget:
    place_id: str = ""
    link_code: str = ""
    share_code: str = ""
    follow_user_id: str = ""
    raw_input: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def parse_private_server_or_place(
    place_id_or_url: str = "",
    private_link: str = "",
    follow_user_id: str = "",
) -> ParsedRobloxTarget:
    """Parse Place ID, Roblox game URL, privateServerLinkCode, or /share?code= link."""
    raw = (private_link or place_id_or_url or "").strip()
    place_id = ""
    link_code = ""
    share_code = ""
    follow = re.sub(r"\D", "", follow_user_id or "")

    clean_place = (place_id_or_url or "").strip()
    if clean_place.isdigit():
        place_id = clean_place
    elif clean_place:
        m_game = re.search(r"roblox\.com/games/(\d+)", clean_place)
        if m_game:
            place_id = m_game.group(1)

    if private_link:
        p = urlparse(private_link.strip())
        qs = parse_qs(p.query)
        if "privateServerLinkCode" in qs and qs["privateServerLinkCode"]:
            link_code = qs["privateServerLinkCode"][0].strip()
        if "code" in qs and qs["code"]:
            share_code = qs["code"][0].strip()
        m_game2 = re.search(r"roblox\.com/games/(\d+)", private_link)
        if m_game2 and not place_id:
            place_id = m_game2.group(1)
        if not link_code and not share_code and re.fullmatch(r"[A-Za-z0-9_-]{8,}", private_link.strip()):
            # Raw link code
            if private_link.strip().isdigit():
                link_code = private_link.strip()
            else:
                share_code = private_link.strip()

    return ParsedRobloxTarget(
        place_id=place_id,
        link_code=link_code,
        share_code=share_code,
        follow_user_id=follow,
        raw_input=raw,
    )


def build_roblox_uri(target: ParsedRobloxTarget) -> str:
    """Build a Roblox deep-link URI or fallback share URL."""
    if target.follow_user_id and target.place_id:
        return f"roblox://experiences/start?placeId={target.place_id}&followUserId={target.follow_user_id}"
    if target.follow_user_id:
        return f"roblox://followUserId={target.follow_user_id}"
    if target.place_id and target.link_code:
        return f"roblox://experiences/start?placeId={target.place_id}&linkCode={target.link_code}"
    if target.share_code and target.place_id:
        return f"https://www.roblox.com/share?code={target.share_code}&type=Server"
    if target.share_code:
        return f"https://www.roblox.com/share?code={target.share_code}&type=Server"
    if target.place_id:
        return f"roblox://experiences/start?placeId={target.place_id}"
    raise ValueError("Informe um Place ID ou link de servidor privado válido.")


def detect_roblox_executables() -> dict[str, Any]:
    """Detect installed Roblox Player / Bloxstrap / Fishstrap binaries without launching them."""
    local_app = Path(os.environ.get("LOCALAPPDATA", ""))
    candidates: list[str] = []

    versions_dir = local_app / "Roblox" / "Versions"
    if versions_dir.exists():
        for exe in sorted(versions_dir.glob("*/RobloxPlayerBeta.exe"), reverse=True):
            candidates.append(str(exe))

    for strap in (
        local_app / "Bloxstrap" / "Bloxstrap.exe",
        local_app / "Fishstrap" / "Fishstrap.exe",
    ):
        if strap.exists():
            candidates.append(str(strap))

    return {
        "found": len(candidates) > 0,
        "primary": candidates[0] if candidates else "",
        "executables": candidates,
    }


def launch_instance(
    *,
    place_id: str = "8304191830",
    private_server_link: str = "",
    follow_user_id: str = "",
    account_alias: str = "",
    cookie: str = "",
    auth_api_base: str = "https://auth.roblox.com",
    auth_ticket: str = "",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Launch a Roblox game instance (using official Auth Ticket when an account cookie is present)."""
    target = parse_private_server_or_place(
        place_id_or_url=place_id,
        private_link=private_server_link,
        follow_user_id=follow_user_id,
    )
    used_ticket = False
    clean_cookie = (cookie or "").strip()
    if auth_ticket:
        uri = build_authenticated_player_uri(
            auth_ticket,
            place_id=target.place_id,
            link_code=target.link_code,
            follow_user_id=target.follow_user_id,
        )
        used_ticket = True
    elif clean_cookie and (target.place_id or target.follow_user_id) and not target.share_code:
        if dry_run:
            uri = build_authenticated_player_uri(
                "DRYRUN-TICKET",
                place_id=target.place_id,
                link_code=target.link_code,
                follow_user_id=target.follow_user_id,
            )
        else:
            ticket = fetch_auth_ticket(clean_cookie, auth_api_base=auth_api_base)
            uri = build_authenticated_player_uri(
                ticket,
                place_id=target.place_id,
                link_code=target.link_code,
                follow_user_id=target.follow_user_id,
            )
        used_ticket = True
    else:
        uri = build_roblox_uri(target)

    if not dry_run:
        os.startfile(uri)  # noqa: S606 - intentional Windows protocol URI launch
    return {
        "ok": True,
        "dry_run": dry_run,
        "authenticated": used_ticket,
        "account_alias": account_alias,
        "uri": uri,
        "target": target.to_dict(),
    }
