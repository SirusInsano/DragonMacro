"""Self-hostable SQLite HTTP Hub server for DragonHub community route/macro packs."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
import threading
from typing import Any
from urllib.parse import parse_qs, urlparse
import uuid

from dragonmacro.games.pack_format import sanitize_pack, validate_pack
from dragonmacro.marketplace.models import utc_now_iso


class MarketplaceHubServer:
    """Lightweight community catalog HTTP server backed by SQLite."""

    def __init__(self, db_path: Path, host: str = "127.0.0.1", port: int = 8795) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.host = host
        self.port = int(port)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_db()
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def _init_db(self) -> None:
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS items (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    game_id TEXT NOT NULL,
                    game_name TEXT NOT NULL,
                    place_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    author TEXT NOT NULL,
                    version TEXT NOT NULL,
                    downloads INTEGER NOT NULL DEFAULT 0,
                    likes INTEGER NOT NULL DEFAULT 0,
                    tags_json TEXT NOT NULL,
                    pack_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            self._conn.commit()

    def list_items(self, game_id: str | None = None, place_id: str | None = None, query: str = "") -> list[dict[str, Any]]:
        with self._lock:
            sql = "SELECT * FROM items WHERE 1=1"
            params: list[Any] = []
            if game_id and game_id != "all":
                sql += " AND game_id = ?"
                params.append(game_id)
            if place_id:
                sql += " AND place_id = ?"
                params.append(place_id)
            if query.strip():
                like = f"%{query.strip()}%"
                sql += " AND (title LIKE ? OR summary LIKE ? OR game_name LIKE ? OR author LIKE ?)"
                params.extend([like, like, like, like])
            sql += " ORDER BY downloads DESC, created_at DESC LIMIT 200"
            rows = self._conn.execute(sql, params).fetchall()

        out: list[dict[str, Any]] = []
        for r in rows:
            out.append(
                {
                    "id": r["id"],
                    "title": r["title"],
                    "summary": r["summary"],
                    "game_id": r["game_id"],
                    "game_name": r["game_name"],
                    "place_id": r["place_id"],
                    "category": r["category"],
                    "author": r["author"],
                    "version": r["version"],
                    "downloads": r["downloads"],
                    "likes": r["likes"],
                    "tags": json.loads(r["tags_json"]),
                    "pack": json.loads(r["pack_json"]),
                    "created_at": r["created_at"],
                }
            )
        return out

    def get_item(self, item_id: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not r:
            return None
        return {
            "id": r["id"],
            "title": r["title"],
            "summary": r["summary"],
            "game_id": r["game_id"],
            "game_name": r["game_name"],
            "place_id": r["place_id"],
            "category": r["category"],
            "author": r["author"],
            "version": r["version"],
            "downloads": r["downloads"],
            "likes": r["likes"],
            "tags": json.loads(r["tags_json"]),
            "pack": json.loads(r["pack_json"]),
            "created_at": r["created_at"],
        }

    def insert_pack(self, pack_raw: dict[str, Any]) -> dict[str, Any]:
        clean = sanitize_pack(pack_raw)
        ok, errs = validate_pack(clean)
        if not ok:
            raise ValueError("; ".join(errs))

        item_id = str(clean.get("pack_id") or f"hub-{uuid.uuid4().hex[:10]}")
        clean["pack_id"] = item_id
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO items
                (id, title, summary, game_id, game_name, place_id, category, author, version, downloads, likes, tags_json, pack_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT downloads FROM items WHERE id = ?), 0),
                        COALESCE((SELECT likes FROM items WHERE id = ?), 0), ?, ?, ?)
                """,
                (
                    item_id,
                    str(clean["name"]),
                    str(clean.get("description", "")),
                    str(clean["game_id"]),
                    str(clean["game_name"]),
                    str(clean["place_id"]),
                    str(clean.get("category", "route")),
                    str(clean.get("author", "Comunidade")),
                    str(clean.get("version", "1.0.0")),
                    item_id,
                    item_id,
                    json.dumps(clean.get("tags", []), ensure_ascii=False),
                    json.dumps(clean, ensure_ascii=False),
                    now,
                ),
            )
            self._conn.commit()
        return self.get_item(item_id) or {}

    def increment_download(self, item_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("UPDATE items SET downloads = downloads + 1 WHERE id = ?", (item_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def start(self, background: bool = True) -> int:
        hub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send_json(self, code: int, obj: Any) -> None:
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                u = urlparse(self.path)
                if u.path == "/api/v1/health":
                    return self._send_json(200, {"ok": True, "service": "DragonHub"})
                if u.path == "/api/v1/items":
                    qs = parse_qs(u.query)
                    gid = (qs.get("game_id") or [None])[0]
                    pid = (qs.get("place_id") or [None])[0]
                    q = (qs.get("q") or [""])[0]
                    return self._send_json(200, {"ok": True, "items": hub.list_items(game_id=gid, place_id=pid, query=q)})
                if u.path.startswith("/api/v1/items/"):
                    item_id = u.path.split("/")[4] if len(u.path.split("/")) >= 5 else ""
                    item = hub.get_item(item_id)
                    if not item:
                        return self._send_json(404, {"ok": False, "error": "Not found"})
                    return self._send_json(200, {"ok": True, "item": item})
                return self._send_json(404, {"ok": False, "error": "Not found"})

            def do_POST(self) -> None:
                u = urlparse(self.path)
                length = int(self.headers.get("Content-Length") or "0")
                if length > 2 * 1024 * 1024:
                    return self._send_json(413, {"ok": False, "error": "Payload too large"})
                raw = self.rfile.read(length) if length > 0 else b"{}"
                if u.path == "/api/v1/items":
                    try:
                        body = json.loads(raw.decode("utf-8"))
                        pack = body.get("pack", body) if isinstance(body, dict) else {}
                        item = hub.insert_pack(pack)
                        return self._send_json(201, {"ok": True, "item": item})
                    except Exception as exc:
                        return self._send_json(400, {"ok": False, "error": str(exc)})
                if u.path.startswith("/api/v1/items/") and u.path.endswith("/download"):
                    parts = u.path.split("/")
                    if len(parts) >= 5:
                        ok = hub.increment_download(parts[4])
                        return self._send_json(200 if ok else 404, {"ok": ok})
                return self._send_json(404, {"ok": False, "error": "Not found"})

        self._httpd = ThreadingHTTPServer((self.host, self.port), Handler)
        actual_port = int(self._httpd.server_address[1])
        self.port = actual_port
        if background:
            self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
            self._thread.start()
        else:
            self._httpd.serve_forever()
        return actual_port

    def stop(self) -> None:
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        with self._lock:
            self._conn.close()
