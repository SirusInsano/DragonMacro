"""DragonMacro CLI & Desktop entry point."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

# Ensure project root is importable when invoked via absolute path
_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def run_check() -> int:
    from dragonmacro import __version__
    from dragonmacro.games.registry import GameRegistry
    from dragonmacro.multi_roblox.launcher import detect_roblox_executables
    from dragonmacro.multi_roblox.mutex import probe_external_mutex
    from dragonmacro.paths import AppPaths
    from dragonmacro.security.dpapi import protect_str, unprotect_str
    from dragonmacro.vision.ocr import OcrEngine

    paths = AppPaths.default()
    paths.ensure_dirs()
    reg = GameRegistry(paths.games_dir)
    ocr = OcrEngine()
    probe = probe_external_mutex("ROBLOX_singletonMutex")
    rbx = detect_roblox_executables()

    # Non-destructive DPAPI roundtrip check
    token = protect_str("DragonMacro-SelfCheck")
    roundtrip_ok = unprotect_str(token) == "DragonMacro-SelfCheck"

    print(f"DragonMacro v{__version__} — Autodiagnóstico")
    print(f"  Raiz: {paths.root_dir}")
    print(f"  Dados: {paths.data_dir}")
    print(f"  DPAPI Windows: {'OK' if roundtrip_ok else 'FALHOU'}")
    print(f"  Jogos registrados: {len(reg.list_games())} ({', '.join(g['name'] for g in reg.list_games())})")
    print(f"  Roblox encontrado: {rbx['found']} ({rbx['primary'] or 'não localizado'})")
    print(f"  ROBLOX_singletonMutex: {probe}")
    print(f"  OCR disponível: {ocr.status()['available']}")
    return 0 if roundtrip_ok else 1


def run_import_nitmas(zip_path: str | None) -> int:
    from dragonmacro.games.anime_adventures import import_assets_from_nitmas_zip
    from dragonmacro.paths import AppPaths

    paths = AppPaths.default()
    paths.ensure_dirs()
    target = Path(zip_path) if zip_path else paths.nitmas_zip
    res = import_assets_from_nitmas_zip(target, paths.games_dir)
    print("Ativos declarativos importados com sucesso:")
    for k, v in res.items():
        print(f"  {k}: {v}")
    return 0


def run_hub_server(host: str, port: int) -> int:
    from dragonmacro.marketplace.server import MarketplaceHubServer
    from dragonmacro.paths import AppPaths

    paths = AppPaths.default()
    paths.ensure_dirs()
    srv = MarketplaceHubServer(paths.marketplace_db, host=host, port=port)
    actual_port = srv.start(background=False)
    print(f"DragonHub Server ativo em http://{host}:{actual_port}")
    return 0


def main(argv: list[str] | None = None) -> int:
    if os.name == "nt" and Path("F:/Temp").exists():
        os.environ.setdefault("TEMP", "F:/Temp")
        os.environ.setdefault("TMP", "F:/Temp")

    parser = argparse.ArgumentParser(description="DragonMacro Suite")
    parser.add_argument("--check", action="store_true", help="Executa autodiagnóstico rápido e encerra.")
    parser.add_argument("--import-nitmas", action="store_true", help="Importa rotas/padrões/imagens do NITMAS ZIP.")
    parser.add_argument("--zip-path", type=str, default=None, help="Caminho opcional para o NITMAS ZIP.")
    parser.add_argument("--hub-server", action="store_true", help="Inicia servidor da Loja Comunitária DragonHub.")
    parser.add_argument("--host", type=str, default="127.0.0.1", help="Host do servidor DragonHub.")
    parser.add_argument("--port", type=int, default=8795, help="Porta do servidor DragonHub.")
    args = parser.parse_args(argv)

    if args.check:
        return run_check()
    if args.import_nitmas:
        return run_import_nitmas(args.zip_path)
    if args.hub_server:
        return run_hub_server(args.host, args.port)

    from dragonmacro.ui.main_window import launch_desktop_app

    return launch_desktop_app()


if __name__ == "__main__":
    raise SystemExit(main())
