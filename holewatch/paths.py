"""
holewatch.paths
-----------------
Cross-platform path resolution.

Each platform has different conventions for where apps should store their
data, config, and logs. We use the platform-native location by default
but allow override via config or environment variable.

Resolution order (first wins):
1. ``HOLEWATCH_HOME`` env var — if set, every path lives under it
2. ``HOLEWATCH_DATA_DIR`` env var — overrides only the data dir
3. Platform-native default (XDG on Linux, ~/Library on macOS, %APPDATA% on Windows)

Why XDG?  The XDG Base Directory spec is the most widely-respected
convention that also happens to be correct (separate dirs for config
that can be backed up vs. data that can grow large). Most modern
Linux and macOS tools follow it.
"""

from __future__ import annotations

import os
import platform
import sys
from pathlib import Path


# Environment variables the user (or a wrapper) can set to override defaults.
ENV_HOME    = "HOLEWATCH_HOME"      # override everything
ENV_DATA    = "HOLEWATCH_DATA_DIR"  # override only data dir
ENV_CONFIG  = "HOLEWATCH_CONFIG"    # override only config file path


# Subdirectory names within the data dir. These are stable; don't rename
# them or existing installs will lose their data.
DIR_DB        = "holewatch.db"      # SQLite database (file, not dir)
DIR_DASH      = "dashboard"           # generated index.html
DIR_VENDOR    = "vendor"              # chart.js, luxon, etc. (future)
DIR_LOGS      = "logs"                # one log per script
DIR_CACHE     = "cache"               # http response cache, etc.
DIR_BACKUPS   = "backups"             # auto-rotated db snapshots
FILE_CONFIG   = "config.toml"         # the main config file


def _platform_default_root() -> Path:
    """The platform-native root for app data.

    Returns a Path that already includes the app name. Caller decides
    whether to use it as data_dir, config_dir, or log_dir base.
    """
    system = platform.system()
    if system == "Darwin":   # macOS
        return Path.home() / "Library" / "Application Support" / "holewatch"
    if system == "Windows":
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / "holewatch"
        # Fallback for unusual Windows configurations
        return Path.home() / "AppData" / "Roaming" / "holewatch"
    # Linux and other Unix: XDG Base Directory spec
    xdg_data = os.environ.get("XDG_DATA_HOME")
    if xdg_data:
        return Path(xdg_data) / "holewatch"
    return Path.home() / ".local" / "share" / "holewatch"


def _platform_default_config_dir() -> Path:
    """Where the config file should live.

    macOS: config is in the data dir (no separate config dir there).
    Linux: XDG_CONFIG_HOME defaults to ~/.config.
    Windows: alongside the data dir.
    """
    system = platform.system()
    if system == "Darwin":
        return _platform_default_root()  # same as data
    if system == "Windows":
        return _platform_default_root()  # same as data
    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    if xdg_config:
        return Path(xdg_config) / "holewatch"
    return Path.home() / ".config" / "holewatch"


def _platform_default_log_dir() -> Path:
    """Where log files should go."""
    system = platform.system()
    if system == "Darwin":
        return Path.home() / "Library" / "Logs" / "holewatch"
    if system == "Windows":
        # No real convention; just stick logs next to the data
        return _platform_default_root() / "logs"
    xdg_state = os.environ.get("XDG_STATE_HOME")
    if xdg_state:
        return Path(xdg_state) / "holewatch"
    return Path.home() / ".local" / "state" / "holewatch"


class Paths:
    """Resolved paths for a single holewatch installation.

    Build via :func:`default_paths` or :func:`paths_from_env`. Once built,
    all attributes are absolute Paths and the relevant parent directories
    exist on disk.
    """

    def __init__(self, root: Path, *, data_dir: Path | None = None,
                 config_dir: Path | None = None, log_dir: Path | None = None):
        # If env says everything is in one place, use that
        env_home = os.environ.get(ENV_HOME)
        if env_home:
            root = Path(env_home).expanduser().resolve()
            self.root         = root
            self.data_dir     = root
            self.config_dir   = root
            self.config_file  = root / FILE_CONFIG
            self.log_dir      = root / "logs"
            self.db_path      = root / DIR_DB
            self.dashboard_dir = root / DIR_DASH
            self.cache_dir    = root / DIR_CACHE
            self.backup_dir   = root / DIR_BACKUPS
        else:
            self.root         = root
            self.data_dir     = (data_dir or root).resolve()
            self.config_dir   = (config_dir or root).resolve()
            self.log_dir      = (log_dir or root / DIR_LOGS).resolve()
            self.config_file  = Path(os.environ.get(ENV_CONFIG) or self.config_dir / FILE_CONFIG)
            self.db_path      = self.data_dir / DIR_DB
            self.dashboard_dir = self.data_dir / DIR_DASH
            self.cache_dir    = self.data_dir / DIR_CACHE
            self.backup_dir   = self.data_dir / DIR_BACKUPS

        # Per-script log files (rotated by the user, not the app)
        self.collector_log = self.log_dir / "collector.log"
        self.wh_intel_log  = self.log_dir / "wh_intel.log"
        self.dashboard_log = self.log_dir / "dashboard.log"
        self.server_log    = self.log_dir / "server.log"
        self.init_log      = self.log_dir / "init.log"

    def ensure(self) -> None:
        """Create any missing directories. Idempotent."""
        for d in (self.data_dir, self.config_dir, self.log_dir,
                  self.dashboard_dir, self.cache_dir, self.backup_dir):
            d.mkdir(parents=True, exist_ok=True)

    def __repr__(self) -> str:
        return (f"Paths(root={self.root}, data_dir={self.data_dir}, "
                f"config_file={self.config_file})")


def default_paths() -> Paths:
    """Return paths using platform-native defaults.

    Honors HOLEWATCH_DATA_DIR and HOLEWATCH_CONFIG env overrides.
    """
    data_dir_env   = os.environ.get(ENV_DATA)
    config_file_env = os.environ.get(ENV_CONFIG)
    log_dir_env    = os.environ.get("HOLEWATCH_LOG_DIR")

    root = _platform_default_root()
    config_dir = _platform_default_config_dir()
    log_dir    = _platform_default_log_dir()

    paths = Paths(
        root,
        data_dir=Path(data_dir_env).expanduser() if data_dir_env else None,
        config_dir=Path(config_file_env).expanduser().parent if config_file_env else config_dir,
        log_dir=Path(log_dir_env).expanduser() if log_dir_env else None,
    )
    paths.ensure()
    return paths


def paths_from_config(data_dir: str | Path, config_dir: str | Path | None = None,
                      log_dir: str | Path | None = None) -> Paths:
    """Build paths from explicit values, usually read out of config.toml."""
    return Paths(
        Path(data_dir).expanduser().resolve(),
        config_dir=Path(config_dir).expanduser().resolve() if config_dir else None,
        log_dir=Path(log_dir).expanduser().resolve() if log_dir else None,
    )


def paths_from_config_or_env(config_override: str | Path | None = None) -> Paths:
    """Resolve paths with this precedence:

    1. ``config_override`` argument (CLI --config)
    2. ``HOLEWATCH_CONFIG`` env var (full path to config file)
    3. Platform default
    """
    if config_override:
        config_file = Path(config_override).expanduser().resolve()
        if not config_file.exists():
            # Caller hasn't initialized yet — fall back to defaults
            return default_paths()
        # Read data_dir from the config to determine root
        from . import config as _cfg
        cfg = _cfg.load(config_file)
        if cfg.paths.data_dir:
            return paths_from_config(
                cfg.paths.data_dir,
                config_dir=str(config_file.parent),
                log_dir=cfg.paths.log_dir or None,
            )
        return default_paths()
    return default_paths()


def is_windows() -> bool:
    return sys.platform.startswith("win")


def is_macos() -> bool:
    return sys.platform == "darwin"


def is_linux() -> bool:
    return sys.platform.startswith("linux")
