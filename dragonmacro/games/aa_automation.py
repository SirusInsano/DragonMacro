"""Anime Adventures lobby navigation, popup dismissal, mode entry & stage state machine."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
import time
from typing import Any

import cv2
import numpy as np

from dragonmacro.automation.build_order import execute_build_order
from dragonmacro.automation.placement import generate_pattern_points
from dragonmacro.automation.recorder import play_route
from dragonmacro.multi_roblox.launcher import launch_instance
from dragonmacro.vision.findtext import find_pattern
from dragonmacro.vision.ocr import OcrBox, OcrEngine

_BASE_W = 800
_BASE_H = 599

# Baseline 800x599 client button centers (icon tile center, measured on AA UPD 21.0.0 / 21.5.0)
_DEFAULT_LOBBY_BUTTONS: dict[str, tuple[int, int]] = {
    "areas": (765, 474),
    "play": (87, 305),
    "dungeon": (41, 415),
    "items": (35, 305),
    "popup_close": (760, 213),
    "center_card": (400, 320),
}

MODE_AREA_KEYWORDS: dict[str, tuple[str, ...]] = {
    "summer": ("evento de verao", "summer event", "summer island", "verao", "misty village", "summer", "beach", "event"),
    "dungeon": ("entrar na masmorra", "corrida de masmorra", "dungeon", "masmorra", "infinity mansion", "mansion"),
    "story": ("regular stages", "area de jogo", "play", "story", "jogar"),
    "raid": ("incursoes", "raids", "raid"),
    "castle": ("mansao do infinito", "infinity castle", "castle", "infinito"),
    "challenge": ("desafios", "challenges", "challenge"),
    "portal": ("portals", "portal", "regular stages", "area de jogo", "play"),
    "artifact": ("artifact", "incursoes", "raids", "raid", "event"),
    "relic": ("relic", "incursoes", "raids", "raid", "event"),
    "party": ("regular stages", "area de jogo", "play", "party"),
}

_LEFT_HUD_WORDS = (
    "units", "unidades", "store", "loja", "items", "itens",
    "play", "jogar", "trade", "troca", "summon", "invocar",
    "dungeon", "masmorra", "servers", "servidores",
)
_RIGHT_HUD_WORDS = ("guild", "guilda", "profile", "perfil", "areas", "missoes")
# Strictly real modal popups in middle/right area — never match top banners like "Time Until Daily Rewards"
_POPUP_WORDS = ("dont miss", "miss out", "try now", "infinity mansion this", "nao perca", "experimentou a mansao", "torneio desta semana")
_MENU_ACTION_WORDS = (
    "join matchmaking",
    "encontrar partida",
    "find match",
    "matchmaking",
    "busca de partidas",
    "enter dungeon",
    "entrar na masmorra",
    "select act",
    "select map",
    "create room",
    "play here",
    "jogue aqui",
    "where do you want to play",
    "abrir portal",
    "comecar",
    "opened a portal",
)
_MENU_AREA_WORDS = (
    "play",
    "area de jogo",
    "regular stages",
    "raids",
    "incursoes",
    "summer",
    "evento de verao",
    "misty village",
    "dungeon",
    "masmorra",
    "castle",
    "mansao do infinito",
    "challenge",
    "desafios",
    "summon",
    "invocar",
    "portals",
    "evolve",
    "evolucao",
    "infinity",
)
_MATCHING_WORDS = ("finding match", "searching for", "match found", "teleporting", "procurando partida", "entrando no servidor")
# Roblox "human verification" captcha that shows after Find Match (DevRealm-documented prompts).
_CAPTCHA_PROMPT_WORDS = (
    "enter the code",
    "type the numbers",
    "enter code",
    "type the code",
    "captcha",
    "verification",
    "human verification",
    "digite o codigo",
    "digite os numeros",
    "verificacao",
)
_CAPTCHA_VERIFY_WORDS = ("verify", "submit", "confirm", "enviar", "verificar", "continuar", "continue")
_CAPTCHA_CODE_RE = re.compile(r"^[A-Za-z0-9]{3,8}$")
_STAGE_WORDS = ("vote start", "auto skip", "skip wave", "choose a card", "select a card", "wave ", "onda ")


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


def scale_pt(x: int, y: int, width: int, height: int) -> tuple[int, int]:
    """Scale 800x599 baseline client coordinates to current `(width, height)`."""
    if width <= 0 or height <= 0:
        return (int(x), int(y))
    sx = int(round(float(x) * float(width) / float(_BASE_W)))
    sy = int(round(float(y) * float(height) / float(_BASE_H)))
    return (max(1, min(width - 1, sx)), max(1, min(height - 1, sy)))


def _scale_region(
    region: tuple[int, int, int, int],
    width: int,
    height: int,
) -> tuple[int, int, int, int]:
    rx, ry, rw, rh = region
    x1, y1 = scale_pt(rx, ry, width, height)
    x2, y2 = scale_pt(rx + rw, ry + rh, width, height)
    return (x1, y1, max(1, x2 - x1), max(1, y2 - y1))


def find_red_close_button(
    frame_bgr: np.ndarray,
    region: tuple[int, int, int, int] = (480, 130, 315, 200),
) -> tuple[int, int] | None:
    """Locate a red 'X' popup close button in the upper-right area of an 800x599 client frame."""
    if frame_bgr is None or getattr(frame_bgr, "size", 0) == 0 or frame_bgr.ndim < 3:
        return None
    ih, iw = frame_bgr.shape[:2]
    rx, ry, rw, rh = _scale_region(region, iw, ih)
    x1 = max(0, min(iw, rx))
    y1 = max(0, min(ih, ry))
    x2 = max(x1, min(iw, rx + rw))
    y2 = max(y1, min(ih, ry + rh))
    roi = frame_bgr[y1:y2, x1:x2]
    if roi.size == 0:
        return None

    b = roi[:, :, 0].astype(np.int16)
    g = roi[:, :, 1].astype(np.int16)
    r = roi[:, :, 2].astype(np.int16)
    mask = (r > 175) & (g < 80) & (b < 80) & ((r - g) > 95) & ((r - b) > 95)
    ys, xs = np.where(mask)
    if len(xs) < 60:
        return None

    cx = int(np.median(xs))
    cy = int(np.median(ys))
    near = (np.abs(xs - cx) <= 24) & (np.abs(ys - cy) <= 24)
    if int(near.sum()) < 50:
        return None
    cxs = xs[near]
    cys = ys[near]
    bw = int(cxs.max() - cxs.min()) + 1
    bh = int(cys.max() - cys.min()) + 1
    if not (8 <= bw <= 60 and 8 <= bh <= 60):
        return None
    return (x1 + int(cxs.mean()), y1 + int(cys.mean()))


def find_ocr_match(
    boxes: list[OcrBox],
    keywords: tuple[str, ...] | list[str],
    *,
    region: tuple[int, int, int, int] | None = None,
    width: int = _BASE_W,
    height: int = _BASE_H,
    exclude_keywords: tuple[str, ...] | list[str] = (),
) -> OcrBox | None:
    """Return the first OCR box matching `keywords` (ordered by keyword priority) inside `region`."""
    scaled_reg = _scale_region(region, width, height) if region is not None else None
    ex_norm = [_norm(k) for k in exclude_keywords if _norm(k)]
    ex_comp = [_compact(k) for k in exclude_keywords if _compact(k)]

    for kw in keywords:
        kw_n = _norm(kw)
        kw_c = _compact(kw)
        if not kw_n and not kw_c:
            continue
        for b in boxes:
            cx = b.x + b.width // 2
            cy = b.y + b.height // 2
            if scaled_reg is not None:
                rx, ry, rw, rh = scaled_reg
                if not (rx <= cx <= rx + rw and ry <= cy <= ry + rh):
                    continue
            bn = _norm(b.text)
            bc = _compact(b.text)
            if any((ek and ek in bn) or (ec and ec in bc) for ek, ec in zip(ex_norm, ex_comp)):
                continue
            if (kw_n and kw_n in bn) or (kw_c and kw_c in bc):
                return b
    return None


def _box_center(box: OcrBox, *, y_offset: int = 0, width: int = _BASE_W, height: int = _BASE_H) -> tuple[int, int]:
    cx = box.x + box.width // 2
    cy = box.y + box.height // 2 + int(round(y_offset * float(height) / float(_BASE_H)))
    return (max(1, min(width - 1, cx)), max(1, min(height - 1, cy)))


def _match_pattern(
    frame_bgr: np.ndarray,
    patterns: dict[str, str],
    names: tuple[str, ...] | list[str],
    *,
    err: float = 0.14,
    region: tuple[int, int, int, int] | None = None,
    gray: np.ndarray | None = None,
    width: int = _BASE_W,
    height: int = _BASE_H,
) -> tuple[int, int] | None:
    scaled_reg = _scale_region(region, width, height) if region is not None else None
    for name in names:
        pat = patterns.get(name)
        if not pat:
            continue
        hits = find_pattern(
            frame_bgr,
            pat,
            region=scaled_reg,
            err1=err,
            err0=err,
            max_matches=1,
            gray_image=gray,
        )
        if hits:
            return (hits[0].center_x, hits[0].center_y)
    return None


def _boxes_outside_region(
    boxes: list[OcrBox],
    region: tuple[int, int, int, int],
    width: int,
    height: int,
) -> bool:
    rx, ry, rw, rh = _scale_region(region, width, height)
    for b in boxes:
        cx = b.x + b.width // 2
        cy = b.y + b.height // 2
        if cx < rx - 4 or cx > rx + rw + 4 or cy < ry - 4 or cy > ry + rh + 4:
            return True
    return False


@dataclass(slots=True)
class AACaptcha:
    """A detected Roblox verification captcha (prompt text + OCR-read code + buttons)."""

    prompt_text: str
    code: str
    code_pt: tuple[int, int] | None = None
    verify_pt: tuple[int, int] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "prompt": self.prompt_text,
            "code": self.code,
            "code_pt": self.code_pt,
            "verify_pt": self.verify_pt,
        }


def find_captcha(
    boxes: list[OcrBox],
    *,
    width: int = _BASE_W,
    height: int = _BASE_H,
) -> AACaptcha | None:
    """Recognise the verification captcha from OCR boxes.

    Returns ``None`` when no prompt word is present. When present, the code is the
    alphanumeric token (3..8 chars) closest to the prompt line that is not itself a
    prompt/verify word — this is exactly the visible code Roblox asks the player to
    retype, so no external solver or API is involved.
    """
    prompt = find_ocr_match(boxes, _CAPTCHA_PROMPT_WORDS, width=width, height=height)
    if prompt is None:
        return None

    banned = {_compact(w) for w in (_CAPTCHA_PROMPT_WORDS + _CAPTCHA_VERIFY_WORDS)}
    prompt_cx = prompt.x + prompt.width // 2
    prompt_cy = prompt.y + prompt.height // 2

    best: OcrBox | None = None
    best_d = float("inf")
    for b in boxes:
        token = str(b.text or "").strip()
        if not _CAPTCHA_CODE_RE.match(token):
            continue
        if _compact(token) in banned:
            continue
        if b is prompt:
            continue
        cx = b.x + b.width // 2
        cy = b.y + b.height // 2
        # Prefer a token right under the prompt, roughly centered.
        dist = abs(cy - prompt_cy) + 0.35 * abs(cx - prompt_cx)
        if cy < prompt_cy - prompt.height:
            dist += 400.0  # strongly discourage tokens above the prompt
        if dist < best_d:
            best_d = dist
            best = b

    verify = find_ocr_match(boxes, _CAPTCHA_VERIFY_WORDS, width=width, height=height)
    return AACaptcha(
        prompt_text=str(prompt.text or "").strip(),
        code=str(best.text or "").strip() if best else "",
        code_pt=_box_center(best, width=width, height=height) if best else None,
        verify_pt=_box_center(verify, width=width, height=height) if verify else None,
    )


@dataclass(slots=True)
class AAFrameAnalysis:
    state: str
    width: int
    height: int
    boxes: list[OcrBox] = field(default_factory=list)
    popup_close_pt: tuple[int, int] | None = None
    lobby_buttons: dict[str, tuple[int, int]] = field(default_factory=dict)
    matches: dict[str, tuple[int, int]] = field(default_factory=dict)
    captcha: AACaptcha | None = None


def analyze_aa_frame(
    frame_bgr: np.ndarray,
    patterns: dict[str, str],
    ocr: OcrEngine | Any,
    *,
    scan_menu: bool = True,
    allow_ocr: bool = True,
    skip_popup: bool = False,
) -> AAFrameAnalysis:
    """Classify the current Anime Adventures frame using ROI FindText first and cropped OCR only as needed."""
    h, w = frame_bgr.shape[:2]
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY) if frame_bgr.ndim == 3 else frame_bgr
    matches: dict[str, tuple[int, int]] = {}

    def ft(names: tuple[str, ...] | list[str], region: tuple[int, int, int, int], err: float = 0.15) -> tuple[int, int] | None:
        return _match_pattern(frame_bgr, patterns, names, err=err, region=region, gray=gray, width=w, height=h)

    # 1) Zero-OCR Fast Path: disconnect / end result / matching
    if ft(("disconnect", "disconnectold"), (180, 140, 440, 320), err=0.12):
        return AAFrameAnalysis(state="disconnected", width=w, height=h)

    win_pt = ft(("victorytext", "victorytext2", "victorytextapril"), (140, 30, 520, 240), err=0.12)
    loss_pt = ft(("defeattext", "defeattext2"), (140, 30, 520, 240), err=0.12)
    if win_pt or loss_pt:
        replay_pt = ft(("replay",), (120, 250, 560, 320), err=0.14)
        next_pt = ft(("nextlevel", "nextlevelforstory", "nexttext"), (120, 250, 560, 320), err=0.14)
        return_pt = ft(("returntolobbysettings",), (120, 250, 560, 320), err=0.14)
        boxes: list[OcrBox] = []
        if allow_ocr and not (replay_pt or next_pt or return_pt):
            boxes = ocr.read_text(frame_bgr, region=_scale_region((120, 250, 560, 320), w, h), min_confidence=0.35)
            b_rep = find_ocr_match(boxes, ("replay", "play again"))
            b_nxt = find_ocr_match(boxes, ("next", "next level"))
            b_ret = find_ocr_match(boxes, ("return to lobby", "lobby"))
            if b_rep:
                replay_pt = _box_center(b_rep, width=w, height=h)
            if b_nxt:
                next_pt = _box_center(b_nxt, width=w, height=h)
            if b_ret:
                return_pt = _box_center(b_ret, width=w, height=h)
        if replay_pt:
            matches["replay"] = replay_pt
        if next_pt:
            matches["next_level"] = next_pt
        if return_pt:
            matches["return_lobby"] = return_pt
        return AAFrameAnalysis(
            state="victory" if win_pt else "defeat",
            width=w,
            height=h,
            boxes=boxes,
            matches=matches,
        )

    if ft(("findingmatch",), (180, 140, 440, 300), err=0.15):
        return AAFrameAnalysis(state="matching", width=w, height=h)

    # 2) Zero-OCR Fast Path: Stage controls
    vote_pt = ft(("votestart", "votestartlaptop"), (160, 15, 480, 190), err=0.15)
    card_pt = ft(("confirmcard",), (180, 340, 440, 210), err=0.15)
    shrine_deny = ft(("denyshrine",), (150, 150, 500, 380), err=0.15)
    shrine_acc = ft(("shrineaccept",), (150, 150, 500, 380), err=0.15)
    d_cont = ft(("dungeoncontinue", "dungeondeathcontinue"), (150, 150, 500, 380), err=0.15)
    if vote_pt:
        matches["vote_start"] = vote_pt
    if card_pt:
        matches["card_confirm"] = card_pt
    if shrine_deny:
        matches["shrine_deny"] = shrine_deny
    if shrine_acc:
        matches["shrine_accept"] = shrine_acc
    if d_cont:
        matches["dungeon_continue"] = d_cont

    ft_stage = bool(
        vote_pt
        or card_pt
        or shrine_deny
        or shrine_acc
        or d_cont
        or ft(("yen", "yen1", "yen2"), (200, 380, 400, 160), err=0.16)
        or ft(("unitmanager",), (0, 150, 250, 350), err=0.16)
        or ft(("dungeonroomborder", "shrine", "dungeonshop"), (100, 80, 600, 440), err=0.16)
    )
    if ft_stage:
        return AAFrameAnalysis(state="in_stage", width=w, height=h, matches=matches)

    # 3) Fast Lobby & Popup Anchors (FindText + Red X < 1ms)
    lobby_buttons: dict[str, tuple[int, int]] = {
        k: scale_pt(px, py, w, h) for k, (px, py) in _DEFAULT_LOBBY_BUTTONS.items()
    }
    ft_lobby_hits = 0
    area_pt = ft(("areatext",), (710, 435, 90, 90), err=0.15)
    if area_pt:
        lobby_buttons["areas"] = (area_pt[0], max(1, area_pt[1] - int(round(14 * h / _BASE_H))))
        ft_lobby_hits += 1
    dung_pt = ft(("opendungeon",), (0, 355, 95, 100), err=0.15)
    if dung_pt:
        lobby_buttons["dungeon"] = dung_pt
        ft_lobby_hits += 1
    if ft(("lobbytext", "lobbytext2", "units"), (0, 200, 150, 260), err=0.16):
        ft_lobby_hits += 1
    ft_lobby = ft_lobby_hits >= 1

    exit_notif_pt = None if skip_popup else ft(("exitnotification",), (450, 110, 345, 230), err=0.16)
    red_x_pt = None if skip_popup else find_red_close_button(frame_bgr, region=(480, 130, 315, 200))

    jm_pt = ft(("joinmatchmaking", "matchmakingtext"), (130, 60, 580, 490), err=0.15)
    enter_pt = ft(("enterdungeon", "startstorybutton", "enter", "useportal"), (130, 60, 580, 490), err=0.15)
    portal_pt = ft(("selectportal",), (130, 60, 580, 490), err=0.15)
    if jm_pt:
        matches["join_matchmaking"] = jm_pt
    if enter_pt:
        matches["enter"] = enter_pt
    has_menu_ft = bool(jm_pt or enter_pt or portal_pt)

    if not allow_ocr:
        if exit_notif_pt and ft_lobby:
            return AAFrameAnalysis(
                state="lobby_popup",
                width=w,
                height=h,
                popup_close_pt=exit_notif_pt,
                lobby_buttons=lobby_buttons,
                matches=matches,
            )
        if has_menu_ft:
            return AAFrameAnalysis(state="lobby_menu", width=w, height=h, lobby_buttons=lobby_buttons, matches=matches)
        if ft_lobby:
            return AAFrameAnalysis(state="lobby", width=w, height=h, lobby_buttons=lobby_buttons, matches=matches)
        return AAFrameAnalysis(state="loading", width=w, height=h, lobby_buttons=lobby_buttons, matches=matches)

    # 4) Single Targeted Cropped OCR Path
    boxes: list[OcrBox] = []
    need_right_and_menu = bool(scan_menu or has_menu_ft or red_x_pt or exit_notif_pt)
    if need_right_and_menu:
        # Covers right Areas button (760..798), popup dialog (500..780), and center menus (135..700),
        # while strictly excluding y < 65 banners ("Time Until Daily Rewards", "UPD 21.0.0").
        boxes = ocr.read_text(frame_bgr, region=_scale_region((135, 65, 665, 465), w, h), min_confidence=0.35)
    else:
        # Fast-path tiny crop (~200 ms) checking right-hand "Areas" button
        areas_roi = (715, 440, 85, 80)
        boxes = ocr.read_text(frame_bgr, region=_scale_region(areas_roi, w, h), min_confidence=0.35)
        b_areas_fast = find_ocr_match(boxes, ("areas",), region=(720, 420, 80, 120), width=w, height=h)
        if not b_areas_fast and not _boxes_outside_region(boxes, areas_roi, w, h):
            # Not in lobby (e.g. stage or match result): inspect top/center banner ROI cleanly
            boxes.extend(ocr.read_text(frame_bgr, region=_scale_region((160, 20, 480, 200), w, h), min_confidence=0.35))

    if find_ocr_match(boxes, ("disconnected", "desconectado", "error code", "codigo de erro", "same account")):
        return AAFrameAnalysis(state="disconnected", width=w, height=h, boxes=boxes)

    b_win_ocr = find_ocr_match(boxes, ("victory", "vitoria"), region=(160, 30, 480, 220), width=w, height=h)
    b_loss_ocr = find_ocr_match(boxes, ("defeat", "derrota"), region=(160, 30, 480, 220), width=w, height=h)
    if b_win_ocr or b_loss_ocr:
        b_rep = find_ocr_match(boxes, ("replay", "play again", "jogar novamente"))
        b_nxt = find_ocr_match(boxes, ("next", "next level", "proximo"))
        b_ret = find_ocr_match(boxes, ("return to lobby", "lobby", "voltar"))
        if b_rep:
            matches["replay"] = _box_center(b_rep, width=w, height=h)
        if b_nxt:
            matches["next_level"] = _box_center(b_nxt, width=w, height=h)
        if b_ret:
            matches["return_lobby"] = _box_center(b_ret, width=w, height=h)
        return AAFrameAnalysis(
            state="victory" if b_win_ocr else "defeat",
            width=w,
            height=h,
            boxes=boxes,
            matches=matches,
        )

    if find_ocr_match(boxes, _MATCHING_WORDS):
        return AAFrameAnalysis(state="matching", width=w, height=h, boxes=boxes, matches=matches)

    captcha = find_captcha(boxes, width=w, height=h)
    if captcha is not None:
        return AAFrameAnalysis(
            state="captcha",
            width=w,
            height=h,
            boxes=boxes,
            matches=matches,
            captcha=captcha,
        )

    hud_hits = ft_lobby_hits
    b_areas = find_ocr_match(boxes, ("areas",), region=(720, 420, 80, 120), width=w, height=h)
    if b_areas:
        lobby_buttons["areas"] = _box_center(b_areas, y_offset=-16, width=w, height=h)
        hud_hits += 1

    b_play = find_ocr_match(boxes, ("play", "jogar"), region=(50, 250, 80, 100), width=w, height=h)
    if b_play:
        lobby_buttons["play"] = _box_center(b_play, y_offset=-16, width=w, height=h)
        hud_hits += 1

    b_dung = find_ocr_match(boxes, ("dungeon", "masmorra"), region=(0, 360, 75, 110), width=w, height=h)
    if b_dung:
        lobby_buttons["dungeon"] = _box_center(b_dung, y_offset=-16, width=w, height=h)
        hud_hits += 1

    b_items = find_ocr_match(boxes, ("items", "itens"), region=(0, 260, 75, 100), width=w, height=h)
    if b_items:
        lobby_buttons["items"] = _box_center(b_items, y_offset=-16, width=w, height=h)
        hud_hits += 1

    for w_left in _LEFT_HUD_WORDS:
        if find_ocr_match(boxes, (w_left,), region=(0, 210, 135, 250), width=w, height=h):
            hud_hits += 1
    for w_right in _RIGHT_HUD_WORDS:
        if find_ocr_match(boxes, (w_right,), region=(725, 320, 75, 210), width=w, height=h):
            hud_hits += 1

    in_lobby = ft_lobby or bool(b_areas) or hud_hits >= 2

    if not skip_popup and in_lobby:
        b_popup = find_ocr_match(boxes, _POPUP_WORDS, region=(160, 120, 635, 340), width=w, height=h)
        b_accept = find_ocr_match(boxes, ("accept", "aceitar"), region=(500, 220, 280, 160), width=w, height=h)
        if exit_notif_pt or b_popup or (red_x_pt and b_accept):
            close_pt = exit_notif_pt or red_x_pt or scale_pt(760, 213, w, h)
            return AAFrameAnalysis(
                state="lobby_popup",
                width=w,
                height=h,
                boxes=boxes,
                popup_close_pt=close_pt,
                lobby_buttons=lobby_buttons,
                matches=matches,
            )

    if "join_matchmaking" not in matches:
        b_jm = find_ocr_match(
            boxes,
            ("join matchmaking", "encontrar partida", "find match", "matchmaking"),
            region=(130, 65, 580, 480),
            width=w,
            height=h,
        )
        if b_jm:
            matches["join_matchmaking"] = _box_center(b_jm, width=w, height=h)

    if "enter" not in matches:
        b_ent = find_ocr_match(
            boxes,
            (
                "entrar na masmorra",
                "enter dungeon",
                "comecar",
                "opened a portal",
                "abrir",
                "start",
                "enter",
                "play here",
                "jogue aqui",
                "create room",
                "confirm",
            ),
            region=(150, 80, 520, 450),
            width=w,
            height=h,
            exclude_keywords=("abrir portal", "apenas amigos"),
        )
        if b_ent:
            matches["enter"] = _box_center(b_ent, width=w, height=h)

    menu_region = (140, 65, 560, 475)
    menu_area_hits = sum(
        1 for kw in _MENU_AREA_WORDS if find_ocr_match(boxes, (kw,), region=menu_region, width=w, height=h)
    )
    has_menu_ocr = bool(find_ocr_match(boxes, _MENU_ACTION_WORDS, region=menu_region, width=w, height=h))
    if has_menu_ft or has_menu_ocr or (in_lobby and menu_area_hits >= 2):
        return AAFrameAnalysis(
            state="lobby_menu",
            width=w,
            height=h,
            boxes=boxes,
            lobby_buttons=lobby_buttons,
            matches=matches,
        )

    if in_lobby:
        return AAFrameAnalysis(
            state="lobby",
            width=w,
            height=h,
            boxes=boxes,
            lobby_buttons=lobby_buttons,
            matches=matches,
        )

    b_vote = find_ocr_match(boxes, ("vote start", "vote"), region=(180, 20, 440, 180), width=w, height=h)
    if b_vote:
        matches["vote_start"] = _box_center(b_vote, width=w, height=h)
    if b_vote or find_ocr_match(boxes, _STAGE_WORDS):
        return AAFrameAnalysis(state="in_stage", width=w, height=h, boxes=boxes, matches=matches)

    return AAFrameAnalysis(state="loading", width=w, height=h, boxes=boxes, lobby_buttons=lobby_buttons, matches=matches)


class AnimeAdventuresController:
    """State machine orchestrating AA lobby teleport, matchmaking, routes & unit placement."""

    def __init__(self) -> None:
        self.teleported_ts: float = 0.0
        self.pod_walk_attempts: int = 0
        self.areas_scroll_attempts: int = 0
        self.route_executed: bool = False
        self.bo_executed: bool = False
        self.in_stage_confirmed: bool = False
        self.popup_close_attempts: int = 0
        self.popup_cooldown_until: float = 0.0
        self._expect_menu_until: float = 0.0
        self._first_lobby_scan: bool = True
        self._last_stage_ocr_ts: float = 0.0
        self._last_logged_state: str = ""
        self._captcha_attempts: int = 0
        self._captcha_last_code: str = ""
        self._captcha_cooldown_until: float = 0.0

    def reset_run(self) -> None:
        self.teleported_ts = 0.0
        self.pod_walk_attempts = 0
        self.areas_scroll_attempts = 0
        self.route_executed = False
        self.bo_executed = False
        self.in_stage_confirmed = False
        self.popup_close_attempts = 0
        self._expect_menu_until = 0.0

    def _log_state_once(self, engine: Any, key: str, level: str, msg: str) -> None:
        if self._last_logged_state != key:
            self._last_logged_state = key
            engine.log(level, msg)

    def _sleep(self, engine: Any, ms: int) -> None:
        engine.input.sleep_ms(ms, engine._stop_event, engine._pause_event)

    def _handle_menu(
        self,
        engine: Any,
        hwnd: int,
        analysis: AAFrameAnalysis,
        patterns: dict[str, str],
        frame_bgr: np.ndarray,
    ) -> str:
        self.popup_close_attempts = 0
        mode = str(engine.config.get("run.mode", "dungeon")).strip().lower()
        entry_mode = str(engine.config.get("run.entry_mode", "play_here")).strip().lower()
        w, h = analysis.width, analysis.height
        menu_region = (140, 65, 560, 475)

        if entry_mode == "find_match" and "join_matchmaking" in analysis.matches:
            cx, cy = analysis.matches["join_matchmaking"]
            engine._set_action("lobby", "Clicando em Buscar Partida (Matchmaking)")
            self._log_state_once(engine, "menu_jm", "info", f"Clicando em Buscar Partida em ({cx}, {cy}).")
            engine.input.click_client(hwnd, cx, cy, button="left", clicks=1)
            self._expect_menu_until = time.monotonic() + 25.0
            self._sleep(engine, 1200)
            return "clicked_matchmaking"

        if entry_mode == "play_here":
            b_here = find_ocr_match(
                analysis.boxes,
                ("jogue aqui", "play here", "solo", "create"),
                region=menu_region,
                width=w,
                height=h,
            )
            if b_here:
                cx, cy = _box_center(b_here, width=w, height=h)
                engine._set_action("lobby", "Selecionando Jogar Aqui")
                self._log_state_once(engine, "menu_here", "info", f"Clicando em '{b_here.text}' em ({cx}, {cy}).")
                engine.input.click_client(hwnd, cx, cy, button="left", clicks=1)
                self._expect_menu_until = time.monotonic() + 8.0
                self._sleep(engine, 900)
                return "clicked_play_here"

        if mode == "story":
            story_map = str(engine.config.get("run.story_map", "Planet Greenie")).strip()
            story_act = str(engine.config.get("run.story_act", "Act 1")).strip()
            story_diff = str(engine.config.get("run.story_difficulty", "Normal")).strip()
            for target in (story_map, story_act, story_diff):
                if not target:
                    continue
                b_sel = find_ocr_match(analysis.boxes, (target,), region=menu_region, width=w, height=h)
                if b_sel:
                    cx, cy = _box_center(b_sel, width=w, height=h)
                    engine.input.click_client(hwnd, cx, cy, button="left", clicks=1)
                    self._sleep(engine, 350)

        if mode == "portal":
            p_pt = _match_pattern(frame_bgr, patterns, ("selectportal", "useportal"), err=0.16, region=menu_region, width=w, height=h)
            if p_pt:
                engine._set_action("lobby", "Selecionando Portal")
                engine.log("info", f"Clicando em Portal em {p_pt}.")
                engine.input.click_client(hwnd, p_pt[0], p_pt[1], button="left", clicks=1)
                self._expect_menu_until = time.monotonic() + 8.0
                self._sleep(engine, 900)
                return "clicked_portal"

        kws = MODE_AREA_KEYWORDS.get(mode, ("play",))
        menu_area_hits = sum(
            1 for kw in _MENU_AREA_WORDS if find_ocr_match(analysis.boxes, (kw,), region=menu_region, width=w, height=h)
        )
        area_box = find_ocr_match(
            analysis.boxes,
            kws,
            region=menu_region,
            width=w,
            height=h,
            exclude_keywords=("areas", "teleport", "close", "chest"),
        )
        if menu_area_hits >= 2 and area_box:
            cx, cy = _box_center(area_box, width=w, height=h)
            engine._set_action("lobby", f"Teleportando para {area_box.text}")
            engine.log("info", f"Teleporte encontrado: '{area_box.text}' em ({cx}, {cy}) — clicando.")
            engine.input.click_client(hwnd, cx, cy, button="left", clicks=1)
            self.teleported_ts = time.monotonic()
            self.pod_walk_attempts = 0
            self.areas_scroll_attempts = 0
            self._expect_menu_until = self.teleported_ts + 10.0
            self._last_logged_state = "teleported"
            self._sleep(engine, 1400)
            return "clicked_area"

        if "enter" in analysis.matches:
            cx, cy = analysis.matches["enter"]
            engine._set_action("lobby", "Confirmando entrada na partida")
            engine.log("info", f"Clicando no botão de entrada em ({cx}, {cy}).")
            engine.input.click_client(hwnd, cx, cy, button="left", clicks=1)
            self._expect_menu_until = time.monotonic() + 8.0
            self._sleep(engine, 1200)
            return "clicked_enter"

        if area_box:
            cx, cy = _box_center(area_box, width=w, height=h)
            engine._set_action("lobby", f"Teleportando para {area_box.text}")
            engine.log("info", f"Teleporte encontrado: '{area_box.text}' em ({cx}, {cy}) — clicando.")
            engine.input.click_client(hwnd, cx, cy, button="left", clicks=1)
            self.teleported_ts = time.monotonic()
            self.pod_walk_attempts = 0
            self.areas_scroll_attempts = 0
            self._expect_menu_until = self.teleported_ts + 10.0
            self._last_logged_state = "teleported"
            self._sleep(engine, 1400)
            return "clicked_area"

        if self.areas_scroll_attempts < 3:
            cx, cy = scale_pt(400, 300, w, h)
            engine._set_action("lobby", "Procurando modo no menu de Áreas...")
            engine.input.scroll_client(hwnd, cx, cy, -3)
            self.areas_scroll_attempts += 1
            self._expect_menu_until = time.monotonic() + 8.0
            self._sleep(engine, 500)
            return "scrolled_areas"

        self._sleep(engine, 800)
        return "menu_idle"

    def _handle_captcha(
        self,
        engine: Any,
        hwnd: int,
        analysis: AAFrameAnalysis,
        now: float,
    ) -> str:
        """Auto-solve the Roblox verification captcha.

        The code Roblox shows is meant to be read by a human, so the bench reads the
        same glyphs with OCR (RapidOCR), types them into the field, and confirms.
        No external solver service is involved — the answer is literally on screen.
        """
        cap = analysis.captcha
        if cap is None:
            self._sleep(engine, 400)
            return "captcha"

        if now < self._captcha_cooldown_until:
            self._sleep(engine, 400)
            return "captcha"

        code = "".join(ch for ch in str(cap.code or "") if ch.isalnum())
        if len(code) < 3:
            engine._set_action("captcha", "Captcha detectado — aguardando código legível...")
            self._log_state_once(
                engine,
                "captcha_wait",
                "warn",
                "Captcha de verificação detectado, mas o código ainda não foi lido com clareza.",
            )
            self._sleep(engine, 600)
            return "captcha"

        w, h = analysis.width, analysis.height
        self._captcha_attempts += 1
        engine._set_action(
            "captcha",
            f"Resolvendo captcha ({code}) — tentativa {self._captcha_attempts}",
        )
        engine.log("info", f"Captcha de verificação lido: '{code}'. Digitando e confirmando...")

        # 1) Focus the code field (fall back to the code glyph position / center).
        field_pt = cap.code_pt or scale_pt(400, 300, w, h)
        engine.input.click_client(hwnd, int(field_pt[0]), int(field_pt[1]), button="left", clicks=1)
        self._sleep(engine, 260)

        # 2) Clear any stale text, then type the freshly read code.
        for _ in range(len(code) + 6):
            engine.input.tap_key("backspace", hwnd=hwnd)
            if not engine.input.dry_run:
                self._sleep(engine, 35)
        self._sleep(engine, 120)
        engine.input.type_text(code, hwnd=hwnd)
        self._sleep(engine, 220)

        # 3) Confirm (Verify / Submit button).
        verify_pt = cap.verify_pt or scale_pt(400, 380, w, h)
        engine.input.click_client(hwnd, int(verify_pt[0]), int(verify_pt[1]), button="left", clicks=1)
        self._sleep(engine, 1600)

        # Cooldown + reset if the captcha did not clear after several tries.
        if self._captcha_attempts >= 6:
            engine.log(
                "warn",
                "Captcha: 6 tentativas sem sucesso — nova varredura de OCR em alguns segundos.",
            )
            self._captcha_cooldown_until = now + 8.0
            self._captcha_attempts = 0
        return "captcha"

    def _enter_lobby_mode(
        self,
        engine: Any,
        hwnd: int,
        analysis: AAFrameAnalysis,
        now: float,
    ) -> str:
        self.route_executed = False
        self.bo_executed = False
        self.in_stage_confirmed = False
        if self.teleported_ts > 0 and (now - self.teleported_ts) < 14.0 and self.pod_walk_attempts < 3:
            self.pod_walk_attempts += 1
            engine._set_action("lobby", "Entrando no teleporte da área...")
            engine.log("info", f"Caminhando para o pod da área (W #{self.pod_walk_attempts}).")
            engine.input.key_down("w", hwnd=hwnd)
            if not engine.input.dry_run:
                self._sleep(engine, 650)
            engine.input.key_up("w", hwnd=hwnd)
            self._expect_menu_until = now + 10.0
            self._sleep(engine, 900)
            return "walked_to_pod"

        self.teleported_ts = 0.0
        self.pod_walk_attempts = 0
        self.areas_scroll_attempts = 0
        self._expect_menu_until = now + 10.0
        mode = str(engine.config.get("run.mode", "dungeon")).strip().lower()
        btns = analysis.lobby_buttons

        if mode == "dungeon":
            cx, cy = btns.get("dungeon", scale_pt(36, 402, analysis.width, analysis.height))
            engine._set_action("lobby", "Lobby — abrindo Dungeon")
            engine.log("info", f"Lobby detectado — clicando em Dungeon ({cx}, {cy}).")
            engine.input.click_client(hwnd, cx, cy, button="left", clicks=1)
            self._sleep(engine, 900)
            return "clicked_dungeon"

        if mode == "portal":
            cx, cy = btns.get("items", scale_pt(34, 292, analysis.width, analysis.height))
            engine._set_action("lobby", "Lobby — abrindo Items (Portais)")
            engine.log("info", f"Lobby detectado — clicando em Items ({cx}, {cy}).")
            engine.input.click_client(hwnd, cx, cy, button="left", clicks=1)
            self._sleep(engine, 900)
            return "clicked_items"

        if mode == "story":
            cx, cy = btns.get("play", scale_pt(87, 305, analysis.width, analysis.height))
            engine._set_action("lobby", "Lobby — clicando em Play / Jogar (teleporte)")
            engine.log("info", f"Lobby detectado — clicando em Play/Jogar ({cx}, {cy}).")
            engine.input.click_client(hwnd, cx, cy, button="left", clicks=1)
            self.teleported_ts = now
            self._sleep(engine, 1200)
            return "clicked_play"

        cx, cy = btns.get("areas", scale_pt(765, 474, analysis.width, analysis.height))
        engine._set_action("lobby", f"Lobby — clicando em Areas ({mode})")
        engine.log("info", f"Lobby detectado — clicando em Areas/Teleporte ({cx}, {cy}).")
        engine.input.click_client(hwnd, cx, cy, button="left", clicks=1)
        self._sleep(engine, 900)
        return "clicked_areas"

    def _handle_in_stage(
        self,
        engine: Any,
        hwnd: int,
        analysis: AAFrameAnalysis,
        patterns: dict[str, str],
        frame_bgr: np.ndarray,
    ) -> str:
        self.in_stage_confirmed = True
        self.teleported_ts = 0.0
        self.pod_walk_attempts = 0
        self.popup_close_attempts = 0
        w, h = analysis.width, analysis.height

        if "vote_start" in analysis.matches:
            vx, vy = analysis.matches["vote_start"]
            engine._set_action("running", "Partida iniciada — votando Start")
            engine.log("info", f"Partida detectada — clicando em Vote Start ({vx}, {vy}).")
            engine.input.click_client(hwnd, vx, vy, button="left", clicks=1)
            self._sleep(engine, 500)

        # Summer Event / Card picker
        if "card_confirm" in analysis.matches or _match_pattern(
            frame_bgr, patterns, ("pick_card",), err=0.16, region=(180, 80, 440, 200), width=w, height=h
        ):
            picked = None
            for card_name in list(engine.config.get("anime_adventures.cards.priority", []) or []):
                picked = _match_pattern(frame_bgr, patterns, (str(card_name),), err=0.16, region=(100, 120, 600, 320), width=w, height=h)
                if picked:
                    break
            if not picked:
                picked = scale_pt(400, 320, w, h)
            engine.input.click_client(hwnd, picked[0], picked[1], button="left", clicks=1)
            self._sleep(engine, 250)
            if "card_confirm" in analysis.matches:
                cx, cy = analysis.matches["card_confirm"]
                engine.input.click_client(hwnd, cx, cy, button="left", clicks=1)
            self._sleep(engine, 500)

        # Dungeon prompts (shrines / continue)
        if "shrine_deny" in analysis.matches or "shrine_accept" in analysis.matches:
            deny = bool(engine.config.get("anime_adventures.dungeon.deny_shrines", True))
            pt = analysis.matches.get("shrine_deny" if deny else "shrine_accept")
            if pt:
                engine.input.click_client(hwnd, pt[0], pt[1], button="left", clicks=1)
                self._sleep(engine, 400)
        if "dungeon_continue" in analysis.matches:
            px, py = analysis.matches["dungeon_continue"]
            engine.input.click_client(hwnd, px, py, button="left", clicks=1)
            self._sleep(engine, 500)

        game_id = str(engine.config.get("active_game", "anime-adventures"))
        if not self.route_executed:
            map_name = str(engine.config.get("run.story_map", "Planet Greenie"))
            route_data = engine.routes.load_route(game_id, map_name)
            rsteps = route_data.get("steps") or []
            if rsteps:
                engine._set_action("movement", f"Executando rota: {map_name}")
                engine.log("info", f"Dentro da fase — executando rota de movimentação ({map_name}).")
                play_route(
                    rsteps,
                    engine.input,
                    hwnd,
                    stop_event=engine._stop_event,
                    pause_event=engine._pause_event,
                )
            self.route_executed = True

        if not self.bo_executed:
            bo_names = engine.build_orders.list_orders(game_id)
            prof_names = engine.placements.list_profiles(game_id)
            spots = engine.placements.load_profile(game_id, prof_names[0]) if prof_names else []
            if bo_names:
                bo_name = bo_names[0]
                bo_steps = engine.build_orders.load_order(game_id, bo_name)
                if bo_steps:
                    engine._set_action("placing", f"Executando Build Order: {bo_name}")
                    execute_build_order(
                        bo_steps,
                        spots=spots,
                        input_ctrl=engine.input,
                        hwnd=hwnd,
                        stop_event=engine._stop_event,
                        pause_event=engine._pause_event,
                    )
            else:
                enabled_slots = engine.ordered_unit_slots()
                if enabled_slots:
                    pts = spots if spots else generate_pattern_points("grid", count=max(6, len(enabled_slots) * 2))
                    pt_idx = 0
                    engine._set_action("placing", "Posicionando unidades dos slots ativos")
                    for slot_cfg in enabled_slots:
                        if engine._stop_event.is_set():
                            break
                        count = max(1, int(slot_cfg.get("max_placements") or 1))
                        slot_num = int(slot_cfg.get("slot") or 1)
                        for _ in range(min(count, len(pts))):
                            pt = pts[pt_idx % len(pts)]
                            pt_idx += 1
                            engine.input.tap_key(str(slot_num), hwnd=hwnd)
                            engine.input.click_client(hwnd, int(pt.get("x", 400)), int(pt.get("y", 300)))
                            self._sleep(engine, 180)
            self.bo_executed = True

        engine._set_action("running", "Monitorando partida e eventos")
        self._sleep(engine, 1000)
        return "in_stage"

    def step(
        self,
        engine: Any,
        hwnd: int,
        frame_bgr: np.ndarray,
        patterns: dict[str, str],
    ) -> str:
        """Execute one tick of the Anime Adventures automation loop."""
        now = time.monotonic()
        skip_popup = now < self.popup_cooldown_until
        scan_menu = self._first_lobby_scan or (now < self._expect_menu_until) or (now < self._captcha_cooldown_until)
        allow_ocr = True
        if self.in_stage_confirmed and self.route_executed and self.bo_executed:
            allow_ocr = (now - self._last_stage_ocr_ts) >= 4.5
            if allow_ocr:
                self._last_stage_ocr_ts = now

        analysis = analyze_aa_frame(
            frame_bgr,
            patterns,
            engine.ocr,
            scan_menu=scan_menu,
            allow_ocr=allow_ocr,
            skip_popup=skip_popup,
        )
        self._first_lobby_scan = False

        if analysis.state != "captcha":
            self._captcha_attempts = 0
            self._captcha_cooldown_until = 0.0

        if analysis.state == "disconnected":
            engine.log("err", "Desconexão detectada na tela do Roblox.")
            engine._notify_event(
                "disconnect",
                "DragonMacro • Desconectado",
                "Tela de desconexão detectada no Roblox.",
                capture_hwnd=hwnd,
            )
            if engine.config.get("watchdog.rejoin_enabled", True):
                gdef = engine.games.get_game(str(engine.config.get("active_game", "anime-adventures")))
                launch_instance(
                    place_id=gdef.place_id if gdef else "8304191830",
                    private_server_link=str(engine.config.get("multi_roblox.last_private_server", "")),
                    dry_run=engine.input.dry_run,
                )
            self._sleep(engine, 6000)
            return "disconnected"

        if analysis.state in ("victory", "defeat"):
            win = analysis.state == "victory"
            map_name = str(engine.config.get("run.story_map", "Mapa"))
            engine.record_stage_result(win=win, map_name=map_name)
            self.reset_run()
            if not win and engine.config.get("run.stop_after_defeat", False):
                return "stop"
            if engine.config.get("run.return_to_lobby", False) and "return_lobby" in analysis.matches:
                rx, ry = analysis.matches["return_lobby"]
                engine.input.click_client(hwnd, rx, ry, button="left", clicks=1)
            elif win and engine.config.get("run.next_level", False) and "next_level" in analysis.matches:
                nx, ny = analysis.matches["next_level"]
                engine.input.click_client(hwnd, nx, ny, button="left", clicks=1)
            elif "replay" in analysis.matches:
                rx, ry = analysis.matches["replay"]
                engine.input.click_client(hwnd, rx, ry, button="left", clicks=1)
            self._sleep(engine, 2500)
            return "result"

        if analysis.state == "captcha":
            return self._handle_captcha(engine, hwnd, analysis, now)

        if analysis.state == "matching":
            engine._set_action("lobby", "Buscando partida / aguardando teleporte...")
            self._log_state_once(engine, "matching", "info", "Aguardando matchmaking / teleporte...")
            self._sleep(engine, 1200)
            return "matching"

        if analysis.state == "lobby_popup":
            self.popup_close_attempts += 1
            if self.popup_close_attempts > 2:
                engine.log("warn", "Aviso já tentado 2x — ignorando por 30s e continuando no Lobby.")
                self.popup_cooldown_until = now + 30.0
                self.popup_close_attempts = 0
                return self._enter_lobby_mode(engine, hwnd, analysis, now)
            self.teleported_ts = 0.0
            self.pod_walk_attempts = 0
            cx, cy = analysis.popup_close_pt or scale_pt(760, 213, analysis.width, analysis.height)
            engine._set_action("lobby", "Fechando aviso no Lobby...")
            engine.log("info", f"Popup no Lobby detectado — fechando em ({cx}, {cy}).")
            engine.input.click_client(hwnd, cx, cy, button="left", clicks=1)
            self._sleep(engine, 650)
            return "popup_closed"

        if analysis.state == "lobby_menu":
            return self._handle_menu(engine, hwnd, analysis, patterns, frame_bgr)

        if analysis.state == "lobby":
            self.popup_close_attempts = 0
            return self._enter_lobby_mode(engine, hwnd, analysis, now)

        if analysis.state == "in_stage":
            return self._handle_in_stage(engine, hwnd, analysis, patterns, frame_bgr)

        engine._set_action("loading", "Aguardando tela de carregamento...")
        self._sleep(engine, 1000)
        return "loading"
