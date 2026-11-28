"""Multi-channel NotificationHub dispatching to DragonTalk, Discord, Telegram, and WhatsApp."""

from __future__ import annotations

import threading
import time
from typing import Any

from dragonmacro.notifications.channels import (
    DiscordChannel,
    DragonTalkChannel,
    TelegramChannel,
    WhatsAppChannel,
)
from dragonmacro.notifications.models import EventQueue, NotificationEvent
from dragonmacro.security.dpapi import SecretStore
from dragonmacro.storage.config import ConfigStore


class NotificationHub:
    """Broadcasts macro events & screenshots to DragonTalk, Discord, Telegram, and WhatsApp."""

    CHANNEL_ORDER = ("dragontalk", "discord", "telegram", "whatsapp")

    def __init__(
        self,
        config_store: ConfigStore,
        secret_store: SecretStore,
        event_queue: EventQueue,
        *,
        telegram_api_base: str = "https://api.telegram.org",
        whatsapp_callmebot_url: str = "https://api.callmebot.com/whatsapp.php",
        whatsapp_meta_base: str = "https://graph.facebook.com/v21.0",
    ) -> None:
        self.config = config_store
        self.secrets = secret_store
        self.queue = event_queue

        self.dragontalk = DragonTalkChannel()
        self.discord = DiscordChannel()
        self.telegram = TelegramChannel(api_base=telegram_api_base)
        self.whatsapp = WhatsAppChannel()

        self._whatsapp_callmebot_url = whatsapp_callmebot_url
        self._whatsapp_meta_base = whatsapp_meta_base

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._worker: threading.Thread | None = None
        self._last_results: dict[str, dict[str, Any]] = {}

    def start_retry_worker(self, interval_s: float = 15.0) -> None:
        with self._lock:
            if self._worker and self._worker.is_alive():
                return
            self._stop_event.clear()
            self._worker = threading.Thread(
                target=self._retry_loop,
                args=(interval_s,),
                name="DragonMacroNotifyRetry",
                daemon=True,
            )
            self._worker.start()

    def stop_retry_worker(self) -> None:
        self._stop_event.set()
        if self._worker and self._worker.is_alive():
            self._worker.join(timeout=1.5)

    def _retry_loop(self, interval_s: float) -> None:
        while not self._stop_event.wait(interval_s):
            try:
                self.retry_due()
            except Exception:
                pass

    def enabled_channels(self) -> list[str]:
        notif = self.config.get("notifications", {})
        if not notif.get("enabled", True):
            return []
        out: list[str] = []
        for ch in self.CHANNEL_ORDER:
            if bool((notif.get(ch) or {}).get("enabled", False)):
                out.append(ch)
        return out

    def _deliver_to_channel(
        self,
        channel_name: str,
        event: NotificationEvent,
        stats: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        notif = self.config.get("notifications", {})
        attach = bool(notif.get("attach_screenshot", True))
        template = dict(notif.get("template") or {})

        if channel_name == "dragontalk":
            cfg = notif.get("dragontalk") or {}
            return self.dragontalk.send(
                event,
                mode=str(cfg.get("mode", "webhook")),
                webhook_url=self.secrets.get("dragontalk_webhook_url", ""),
                central_url=str(cfg.get("central_url", "")),
                device_token=self.secrets.get("dragontalk_device_token", ""),
                base_url=str(cfg.get("base_url", "")),
                username=self.secrets.get("dragontalk_username", ""),
                password=self.secrets.get("dragontalk_password", ""),
                server_name=str(cfg.get("server_name", "Dragon | Alertas")),
                channel_name=str(cfg.get("channel_name", "general")),
                delivery_target=str(cfg.get("delivery_target", "channel")),
                dm_conversation_id=str(cfg.get("dm_conversation_id", "")),
                attach_screenshot=attach,
                template=template,
                stats=stats,
            )

        if channel_name == "discord":
            cfg = notif.get("discord") or {}
            return self.discord.send(
                event,
                webhook_url=self.secrets.get("discord_webhook_url", ""),
                user_id=self.secrets.get("discord_user_id", ""),
                ping_user=bool(cfg.get("ping_user", False)),
                attach_screenshot=attach,
                template=template,
            )

        if channel_name == "telegram":
            cfg = notif.get("telegram") or {}
            return self.telegram.send(
                event,
                bot_token=self.secrets.get("telegram_bot_token", ""),
                chat_id=str(cfg.get("chat_id", "")),
                attach_screenshot=attach,
                template=template,
            )

        if channel_name == "whatsapp":
            cfg = notif.get("whatsapp") or {}
            return self.whatsapp.send(
                event,
                provider=str(cfg.get("provider", "callmebot")),
                phone=str(cfg.get("phone", "")),
                api_key=self.secrets.get("whatsapp_api_key", ""),
                evolution_base_url=str(cfg.get("evolution_base_url", "")),
                evolution_instance=str(cfg.get("evolution_instance", "")),
                meta_phone_number_id=str(cfg.get("meta_phone_number_id", "")),
                central_url=str(cfg.get("central_url", "")),
                attach_screenshot=attach,
                template=template,
                callmebot_url=self._whatsapp_callmebot_url,
                meta_graph_base=self._whatsapp_meta_base,
            )

        raise ValueError(f"Canal desconhecido: {channel_name}")

    def emit(
        self,
        event: NotificationEvent,
        *,
        stats: dict[str, Any] | None = None,
        queue_on_failure: bool = True,
        channels: list[str] | None = None,
        force: bool = False,
    ) -> dict[str, dict[str, Any]]:
        notif = self.config.get("notifications", {})
        if not force:
            if not notif.get("enabled", True):
                return {}
            allowed_events = set(notif.get("events") or [])
            if event.kind not in ("test",) and allowed_events and event.kind not in allowed_events:
                return {}
            ping_events = set(notif.get("ping_events") or [])
            if event.kind in ping_events:
                event.ping = True

        targets = channels if channels is not None else self.enabled_channels()
        results: dict[str, dict[str, Any]] = {}
        for ch in targets:
            try:
                res = self._deliver_to_channel(ch, event, stats=stats)
                results[ch] = {"ok": True, **res}
            except Exception as exc:
                err_msg = str(exc)
                results[ch] = {"ok": False, "error": err_msg, "queued": False}
                if queue_on_failure:
                    self.queue.enqueue(ch, event, error=err_msg)
                    results[ch]["queued"] = True

        with self._lock:
            for ch, res in results.items():
                self._last_results[ch] = {**res, "ts": time.time()}
        return results

    def emit_async(self, event: NotificationEvent, *, stats: dict[str, Any] | None = None) -> None:
        t = threading.Thread(
            target=self.emit,
            kwargs={"event": event, "stats": stats, "queue_on_failure": True},
            daemon=True,
        )
        t.start()

    def retry_due(self, force_all: bool = False) -> dict[str, int]:
        items = (
            self.queue.due_items(now=time.time() + 10_000_000)
            if force_all
            else self.queue.due_items()
        )
        delivered = 0
        failed = 0
        for item in items:
            evt = self.queue.load_event_from_item(item)
            try:
                self._deliver_to_channel(item.channel, evt)
                self.queue.mark_delivered(item.delivery_id)
                delivered += 1
            except Exception as exc:
                self.queue.mark_failed(item.delivery_id, str(exc))
                failed += 1
        return {"processed": len(items), "delivered": delivered, "failed": failed}

    def send_test(self, channel_name: str | None = None, screenshot_bytes: bytes | None = None) -> dict[str, Any]:
        evt = NotificationEvent(
            kind="test",
            title="DragonMacro • Teste de Notificação",
            message="Conexão validada com sucesso! Seus alertas de vitória, derrota, drops e quedas chegarão aqui.",
            fields=[
                ("Jogo", "Anime Adventures"),
                ("Modo", str(self.config.get("run.mode", "dungeon"))),
                ("Canal", channel_name or "todos habilitados"),
            ],
            game_name="Anime Adventures",
            screenshot_bytes=screenshot_bytes,
        )
        targets = [channel_name] if channel_name else self.enabled_channels()
        if not targets:
            raise ValueError("Nenhum canal de notificação habilitado. Ative DragonTalk, Discord, Telegram ou WhatsApp.")
        res = self.emit(evt, queue_on_failure=False, channels=targets, force=True)
        return {"ok": any(v.get("ok") for v in res.values()), "results": res}

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            last = dict(self._last_results)
        return {
            "enabled": bool(self.config.get("notifications.enabled", True)),
            "active_channels": self.enabled_channels(),
            "last_results": last,
            "queue": self.queue.stats(),
        }
