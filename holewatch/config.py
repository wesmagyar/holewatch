"""
holewatch.config
------------------
Configuration loading, validation, and persistence.

Config format: TOML (chosen for stdlib support on Python 3.11+ and
clean syntax for nested sections).

Resolution order (first wins):
1. ``HOLEWATCH_CONFIG`` env var — full path to a config file
2. ``config.toml`` in the resolved config dir (see :mod:`holewatch.paths`)
3. Empty default config (only useful for ``holewatch init``)

Example config:

.. code-block:: toml

   [paths]
   data_dir = "/Users/jess/Library/Application Support/holewatch"

   [character]
   id = 9143832121
   name = "Jessica Knauer"
   refresh_token = "abc123..."

   [ui]
   host = "0.0.0.0"
   port = 8765
   friendly_label = "My Alliance"

   [[watched_systems]]
   id = 31001097
   name = "J132737"
   label = "Home C3"
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

# tomllib is in the stdlib on Python 3.11+. On 3.10 we need tomli.
if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib  # type: ignore[no-redef]


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class PathConfig:
    """Where files live. data_dir is the only required field."""
    data_dir: str = ""
    log_dir: str = ""

    @classmethod
    def from_toml(cls, data: dict[str, Any]) -> "PathConfig":
        return cls(
            data_dir=str(data.get("data_dir", "")),
            log_dir=str(data.get("log_dir", "")),
        )


@dataclass
class CharacterConfig:
    """EVE character + SSO refresh token."""
    id: int = 0
    name: str = ""
    corp_id: int = 0
    alliance_id: int = 0
    # EVE SSO app client_id. Users register their own at
    # https://developers.eveonline.com/applications — we don't ship a default
    # because (a) each user should own their own app, and (b) the refresh_token
    # is bound to a specific client_id.
    client_id: str = ""
    refresh_token: str = ""

    @classmethod
    def from_toml(cls, data: dict[str, Any]) -> "CharacterConfig":
        return cls(
            id=int(data.get("id", 0) or 0),
            name=str(data.get("name", "")),
            corp_id=int(data.get("corp_id", 0) or 0),
            alliance_id=int(data.get("alliance_id", 0) or 0),
            client_id=str(data.get("client_id", "")),
            refresh_token=str(data.get("refresh_token", "")),
        )


@dataclass
class UIConfig:
    """Dashboard web server + display labels."""
    host: str = "127.0.0.1"   # default to localhost; user must opt into LAN
    port: int = 8765
    friendly_label: str = "Your Alliance"
    # The dashboard's "you" label, e.g. "You: Congregation of Magiks"

    @classmethod
    def from_toml(cls, data: dict[str, Any]) -> "UIConfig":
        return cls(
            host=str(data.get("host", "127.0.0.1")),
            port=int(data.get("port", 8765)),
            friendly_label=str(data.get("friendly_label", "Your Alliance")),
        )


@dataclass
class WatchedSystem:
    """A single system to track WH intel for."""
    id: int
    name: str
    label: str = ""
    notes: str = ""

    def to_toml_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"id": self.id, "name": self.name}
        if self.label:
            d["label"] = self.label
        if self.notes:
            d["notes"] = self.notes
        return d


@dataclass
class CollectionConfig:
    """How often to run the collector and WH intel refresher."""
    # HH:MM in 24h, in the user's local timezone. Comma-separated for multiple.
    collector_times: str = "04:00,16:00"   # twice daily
    wh_intel_interval_min: int = 10        # every 10 min by default
    wh_intel_min_interval_min: int = 8     # skip-guard floor (cron-safe)
    weekly_day: int = 6                     # 0=Mon, 6=Sun
    weekly_time: str = "04:00"

    @classmethod
    def from_toml(cls, data: dict[str, Any]) -> "CollectionConfig":
        return cls(
            collector_times=str(data.get("collector_times", "04:00,16:00")),
            wh_intel_interval_min=int(data.get("wh_intel_interval_min", 10)),
            wh_intel_min_interval_min=int(data.get("wh_intel_min_interval_min", 8)),
            weekly_day=int(data.get("weekly_day", 6)),
            weekly_time=str(data.get("weekly_time", "04:00")),
        )


@dataclass
class Config:
    """Top-level configuration. Pass to :func:`holewatch.db.connect`,
    :func:`holewatch.collector.run`, etc."""

    paths: PathConfig = field(default_factory=PathConfig)
    character: CharacterConfig = field(default_factory=CharacterConfig)
    ui: UIConfig = field(default_factory=UIConfig)
    collection: CollectionConfig = field(default_factory=CollectionConfig)
    watched_systems: list[WatchedSystem] = field(default_factory=list)

    @property
    def is_initialized(self) -> bool:
        """True if the user has completed init — has a character, token, and
        at least one watched system."""
        return (
            self.character.id > 0
            and bool(self.character.refresh_token)
            and len(self.watched_systems) > 0
        )

    def to_toml(self) -> str:
        """Serialize to a TOML string. Suitable for writing to disk."""
        lines: list[str] = []

        # [paths]
        lines.append("[paths]")
        if self.paths.data_dir:
            lines.append(f'data_dir = "{_escape(self.paths.data_dir)}"')
        if self.paths.log_dir:
            lines.append(f'log_dir = "{_escape(self.paths.log_dir)}"')
        lines.append("")

        # [character]
        lines.append("[character]")
        if self.character.id:
            lines.append(f"id = {self.character.id}")
        if self.character.name:
            lines.append(f'name = "{_escape(self.character.name)}"')
        if self.character.corp_id:
            lines.append(f"corp_id = {self.character.corp_id}")
        if self.character.alliance_id:
            lines.append(f"alliance_id = {self.character.alliance_id}")
        if self.character.client_id:
            lines.append(f'client_id = "{_escape(self.character.client_id)}"')
        if self.character.refresh_token:
            lines.append(f'refresh_token = "{_escape(self.character.refresh_token)}"')
        lines.append("")

        # [ui]
        lines.append("[ui]")
        lines.append(f'host = "{_escape(self.ui.host)}"')
        lines.append(f"port = {self.ui.port}")
        lines.append(f'friendly_label = "{_escape(self.ui.friendly_label)}"')
        lines.append("")

        # [collection]
        lines.append("[collection]")
        lines.append(f'collector_times = "{_escape(self.collection.collector_times)}"')
        lines.append(f"wh_intel_interval_min = {self.collection.wh_intel_interval_min}")
        lines.append(f"wh_intel_min_interval_min = {self.collection.wh_intel_min_interval_min}")
        lines.append(f"weekly_day = {self.collection.weekly_day}")
        lines.append(f'weekly_time = "{_escape(self.collection.weekly_time)}"')
        lines.append("")

        # [[watched_systems]]
        for s in self.watched_systems:
            lines.append("[[watched_systems]]")
            lines.append(f"id = {s.id}")
            lines.append(f'name = "{_escape(s.name)}"')
            if s.label:
                lines.append(f'label = "{_escape(s.label)}"')
            if s.notes:
                lines.append(f'notes = "{_escape(s.notes)}"')
            lines.append("")

        return "\n".join(lines).rstrip() + "\n"


def _escape(s: str) -> str:
    """Escape a string for inclusion in a TOML value."""
    return s.replace("\\", "\\\\").replace('"', '\\"')


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

class ConfigError(Exception):
    """Raised when a config file is malformed or has invalid values."""
    pass


def load(path: Path | str) -> Config:
    """Load config from a TOML file.

    Raises:
        FileNotFoundError: if the file doesn't exist
        ConfigError: if the file is invalid TOML or has bad values
    """
    path = Path(path)
    with open(path, "rb") as f:
        try:
            data = tomllib.load(f)
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"Invalid TOML in {path}: {e}") from e

    cfg = Config(
        paths=PathConfig.from_toml(data.get("paths", {})),
        character=CharacterConfig.from_toml(data.get("character", {})),
        ui=UIConfig.from_toml(data.get("ui", {})),
        collection=CollectionConfig.from_toml(data.get("collection", {})),
    )

    # watched_systems is a list of tables in TOML
    for ws in data.get("watched_systems", []):
        if not isinstance(ws, dict):
            raise ConfigError(f"Invalid watched_systems entry: {ws!r}")
        if "id" not in ws or "name" not in ws:
            raise ConfigError(f"watched_systems entry missing id/name: {ws!r}")
        cfg.watched_systems.append(WatchedSystem(
            id=int(ws["id"]),
            name=str(ws["name"]),
            label=str(ws.get("label", "")),
            notes=str(ws.get("notes", "")),
        ))

    _validate(cfg)
    return cfg


def _validate(cfg: Config) -> None:
    """Catch obvious config mistakes before they crash a script."""
    if cfg.ui.port < 1 or cfg.ui.port > 65535:
        raise ConfigError(f"ui.port out of range: {cfg.ui.port}")
    if cfg.collection.wh_intel_interval_min < 1:
        raise ConfigError(f"wh_intel_interval_min must be >= 1")
    if cfg.collection.wh_intel_min_interval_min < 0:
        raise ConfigError(f"wh_intel_min_interval_min must be >= 0")
    if cfg.collection.weekly_day < 0 or cfg.collection.weekly_day > 6:
        raise ConfigError(f"weekly_day must be 0-6, got {cfg.collection.weekly_day}")
    for s in cfg.watched_systems:
        if s.id <= 0:
            raise ConfigError(f"watched_systems entry has invalid id: {s.id}")


def save(cfg: Config, path: Path | str) -> None:
    """Write config to disk. Creates parent directories as needed.

    File is written atomically (write to .tmp, then rename) so a crash
    during write never leaves a half-written config.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(cfg.to_toml())
    os.replace(tmp, path)


def default_config() -> Config:
    """A blank config, suitable as a starting point for `holewatch init`."""
    return Config()
