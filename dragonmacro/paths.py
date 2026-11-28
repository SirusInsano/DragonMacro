"""Centralized filesystem paths for DragonMacro (kept strictly on drive F: by default)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class AppPaths:
    """Resolved paths for DragonMacro runtime data and assets."""

    root_dir: Path
    data_dir: Path
    settings_file: Path
    secrets_file: Path
    accounts_file: Path
    games_dir: Path
    marketplace_dir: Path
    marketplace_db: Path
    screenshots_dir: Path
    logs_dir: Path
    queue_file: Path
    queue_images_dir: Path
    backgrounds_dir: Path
    nitmas_zip: Path
    static_dir: Path

    @classmethod
    def for_root(cls, root_dir: Path, data_dir: Path | None = None) -> "AppPaths":
        root = Path(root_dir).resolve()
        data = Path(data_dir).resolve() if data_dir is not None else (root / "data")
        pkg_dir = Path(__file__).resolve().parent
        return cls(
            root_dir=root,
            data_dir=data,
            settings_file=data / "settings.json",
            secrets_file=data / "secrets.json",
            accounts_file=data / "accounts.json",
            games_dir=data / "games",
            marketplace_dir=data / "marketplace",
            marketplace_db=data / "marketplace_hub.sqlite",
            screenshots_dir=data / "screenshots",
            logs_dir=data / "logs",
            queue_file=data / "notifications_queue.json",
            queue_images_dir=data / "notifications_images",
            backgrounds_dir=data / "backgrounds",
            nitmas_zip=root / "NITMAS-Free-v0.43.0.zip",
            static_dir=pkg_dir / "ui" / "static",
        )

    @classmethod
    def default(cls) -> "AppPaths":
        root = Path(__file__).resolve().parent.parent
        return cls.for_root(root)

    @property
    def dragontalk_profile_dir(self) -> Path:
        return self.data_dir / "dragontalk_web_profile"

    @property
    def setups_dir(self) -> Path:
        return self.data_dir / "setups"

    def ensure_dirs(self) -> None:
        for d in (
            self.data_dir,
            self.games_dir,
            self.marketplace_dir,
            self.screenshots_dir,
            self.logs_dir,
            self.queue_images_dir,
            self.backgrounds_dir,
            self.dragontalk_profile_dir,
            self.setups_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)
