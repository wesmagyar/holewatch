"""
setup.py — only used to register a custom build_py command that
runs tools/write_build_info.py before collecting the package.

We keep pyproject.toml as the source of truth for everything else.
This file is just a thin shim for the cmdclass.
"""

import subprocess
import sys
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py as _build_py


class build_py(_build_py):
    """Custom build_py that captures the git build info first."""

    def run(self) -> None:
        # Run the build-info capture script
        repo_root = Path(__file__).resolve().parent
        script = repo_root / "tools" / "write_build_info.py"
        if script.exists():
            print(">>> Capturing build info (git hash + dirty status)...")
            result = subprocess.run(
                [sys.executable, str(script)],
                cwd=str(repo_root),
            )
            if result.returncode != 0:
                print(
                    ">>> WARNING: build-info capture failed; "
                    "falling back to 'unknown'",
                    file=sys.stderr,
                )
        # Now do the normal build_py
        super().run()


setup(cmdclass={"build_py": build_py})
