"""Strict declarative `.dmacro` pack schema validator (blocks secrets & executable payloads)."""

from __future__ import annotations

import copy
import re
from typing import Any

from dragonmacro.automation.build_order import validate_build_order
from dragonmacro.automation.recorder import validate_step

SCHEMA_VERSION = 1

ALLOWED_PACK_KEYS = {
    "schema_version",
    "pack_id",
    "name",
    "game_id",
    "game_name",
    "place_id",
    "category",
    "author",
    "version",
    "description",
    "tags",
    "routes",
    "placement_profiles",
    "build_orders",
    "patterns",
    "game_settings",
}

ALLOWED_CATEGORIES = {
    "route",
    "build_order",
    "placement",
    "full_pack",
    "macro",
}

_FORBIDDEN_KEY_FRAGMENTS = (
    "webhook",
    "token",
    "cookie",
    "password",
    "senha",
    "api_key",
    "apikey",
    "secret",
    "private_server",
    "robloxsecurity",
    "discord_user_id",
    "chat_id",
    "phone",
    "code_exec",
)

_FORBIDDEN_EXACT_OR_TOKEN_KEYS = re.compile(r"(?:^|[._-])(script|powershell|bash|cmd)(?:$|[._-])", re.IGNORECASE)

_FORBIDDEN_VALUE_RE = re.compile(
    r"(?:__import__\s*\(|eval\s*\(|exec\s*\(|subprocess\.|os\.system\s*\(|"
    r"https://discord\.com/api/webhooks/|_\|WARNING:-DO-NOT-SHARE)",
    re.IGNORECASE,
)


def _scan_for_secrets_or_code(obj: Any, path: str, errors: list[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).lower()
            if _FORBIDDEN_EXACT_OR_TOKEN_KEYS.search(kl):
                errors.append(f"Chave proibida por segurança/privacidade em '{path}.{k}'.")
            else:
                for frag in _FORBIDDEN_KEY_FRAGMENTS:
                    if frag in kl:
                        errors.append(f"Chave proibida por segurança/privacidade em '{path}.{k}'.")
                        break
            _scan_for_secrets_or_code(v, f"{path}.{k}", errors)
    elif isinstance(obj, list):
        if len(obj) > 5000:
            errors.append(f"Lista excede limite de segurança em '{path}'.")
            return
        for idx, item in enumerate(obj):
            _scan_for_secrets_or_code(item, f"{path}[{idx}]", errors)
    elif isinstance(obj, str):
        if len(obj) > 50_000:
            errors.append(f"String excede tamanho máximo em '{path}'.")
            return
        if _FORBIDDEN_VALUE_RE.search(obj):
            errors.append(f"Conteúdo potencialmente inseguro ou credencial detectada em '{path}'.")


def validate_pack(data: dict[str, Any]) -> tuple[bool, list[str]]:
    """Validate a declarative `.dmacro` pack dictionary."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return False, ["Pack deve ser um objeto JSON."]

    unknown = set(data.keys()) - ALLOWED_PACK_KEYS
    if unknown:
        errors.append(f"Chaves não permitidas no pack: {', '.join(sorted(unknown))}")

    sv = data.get("schema_version", SCHEMA_VERSION)
    if sv != SCHEMA_VERSION:
        errors.append(f"schema_version inválido: {sv} (esperado {SCHEMA_VERSION}).")

    for req in ("name", "game_id", "game_name", "place_id"):
        val = str(data.get(req, "")).strip()
        if not val:
            errors.append(f"Campo obrigatório ausente: {req}.")

    place_id = str(data.get("place_id", "")).strip()
    if place_id and not place_id.isdigit():
        errors.append("place_id deve conter apenas dígitos.")

    cat = str(data.get("category", "route")).strip().lower()
    if cat not in ALLOWED_CATEGORIES:
        errors.append(f"Categoria inválida: {cat}")

    # Validate routes
    routes = data.get("routes", {})
    if routes is not None:
        if not isinstance(routes, dict):
            errors.append("'routes' deve ser um mapa {nome_mapa: lista_passos}.")
        else:
            for rname, rsteps in routes.items():
                steps = rsteps.get("steps", []) if isinstance(rsteps, dict) else rsteps
                if not isinstance(steps, list):
                    errors.append(f"Rota '{rname}' deve conter lista de passos.")
                    continue
                for idx, step in enumerate(steps):
                    ok, msg = validate_step(step)
                    if not ok:
                        errors.append(f"Rota '{rname}' passo {idx + 1}: {msg}")

    # Validate placement profiles
    placements = data.get("placement_profiles", {})
    if placements is not None:
        if not isinstance(placements, dict):
            errors.append("'placement_profiles' deve ser um dicionário.")
        else:
            for pname, spots in placements.items():
                if not isinstance(spots, list):
                    errors.append(f"Perfil '{pname}' deve ser uma lista de pontos.")
                    continue
                for idx, spot in enumerate(spots):
                    if not isinstance(spot, dict) or not isinstance(spot.get("x"), (int, float)) or not isinstance(spot.get("y"), (int, float)):
                        errors.append(f"Perfil '{pname}' ponto {idx + 1} inválido.")

    # Validate build orders
    build_orders = data.get("build_orders", {})
    if build_orders is not None:
        if not isinstance(build_orders, dict):
            errors.append("'build_orders' deve ser um dicionário.")
        else:
            for bname, steps in build_orders.items():
                step_list = steps.get("steps", []) if isinstance(steps, dict) else steps
                ok, errs = validate_build_order(step_list)
                if not ok:
                    errors.extend(f"Build '{bname}': {e}" for e in errs)

    # Validate FindText patterns
    patterns = data.get("patterns", {})
    if patterns is not None:
        if not isinstance(patterns, dict):
            errors.append("'patterns' deve ser um dicionário.")
        else:
            for pk, pv in patterns.items():
                txt = pv.get("text", "") if isinstance(pv, dict) else pv
                if not isinstance(txt, str) or not txt.startswith("|<"):
                    errors.append(f"Padrão FindText '{pk}' inválido.")

    _scan_for_secrets_or_code(data, "pack", errors)
    return len(errors) == 0, errors


def sanitize_pack(data: dict[str, Any]) -> dict[str, Any]:
    """Return a clean copy keeping only schema-allowed keys."""
    clean = {k: copy.deepcopy(v) for k, v in data.items() if k in ALLOWED_PACK_KEYS}
    clean.setdefault("schema_version", SCHEMA_VERSION)
    clean.setdefault("category", "route")
    clean.setdefault("version", "1.0.0")
    clean.setdefault("tags", [])
    clean.setdefault("routes", {})
    clean.setdefault("placement_profiles", {})
    clean.setdefault("build_orders", {})
    clean.setdefault("patterns", {})
    clean.setdefault("game_settings", {})
    return clean
