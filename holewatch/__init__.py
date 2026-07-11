"""
holewatch — package version + build identifier.

The `__version__` is the human-meaningful version, normally derived
from a git tag (e.g. "2.0.0" for the tag v2.0.0, "2.0.0-dev" while
working toward v2.0.0).

The `__build__` is the actual on-disk build. It's the short git commit
hash plus a "dirty" flag if the working tree has uncommitted changes
since that commit. That way `holewatch --version` will tell you:

  2.0.0-dev (build g4f3a2b, clean)
  2.0.0-dev (build g4f3a2b, dirty)    # you have uncommitted edits
  2.0.0-dev (build unknown)           # installed from a tarball

This file is normally written by tools/write_build_info.py at
install time (see pyproject.toml's [tool.holewatch] section and
the build_info() function below). If the _build.py module isn't
present, `__build__` falls back to "unknown".
"""

__version__ = "2.0.0-dev"

# Default: unknown. The build_info() call below will replace this
# with a real hash if it can find one.
__build__ = "unknown"


def build_info() -> str:
    """Return a one-line human-readable build string.

    Format: "<short-hash> [clean|dirty]" or "unknown" if no git info
    was found at install time. Used by `holewatch --version` and by
    the status command.
    """
    try:
        from holewatch import _build  # type: ignore
        return f"{_build.HASH} ({_build.STATUS})"
    except ImportError:
        return "unknown"


__all__ = ["__version__", "__build__", "build_info"]
