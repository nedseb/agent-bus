"""Version of this checkout, derived from the git tags created by semantic-release."""

from __future__ import annotations

import subprocess
from pathlib import Path

# Filled in by `git archive` (GitHub source downloads), see .gitattributes.
_ARCHIVE_VERSION = "$Format:%(describe:tags)$"


def get_version() -> str:
    """Return the release tag without its `v`, or `0+unknown` when it cannot be determined."""
    version = _ARCHIVE_VERSION
    if version.startswith("$Format"):
        root = Path(__file__).resolve().parent.parent
        if not (root / ".git").exists():
            return "0+unknown"
        try:
            version = subprocess.run(
                ["git", "-C", str(root), "describe", "--tags", "--always", "--dirty"],
                capture_output=True,
                text=True,
                timeout=2,
                check=True,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return "0+unknown"
    return version.removeprefix("v") or "0+unknown"
