"""Shared pytest fixtures."""
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).parent.parent
# Ensure the worktree's own src/ takes precedence over any editable install
# from the main workspace (which the system-wide pth file may point to).
sys.path.insert(0, str(_REPO_ROOT / "src"))

# Make scripts/ importable as `scripts.<name>` without packaging changes.
sys.path.insert(0, str(_REPO_ROOT))


@pytest.fixture
def fixtures_dir() -> Path:
    return Path(__file__).parent.parent / "fixtures"
