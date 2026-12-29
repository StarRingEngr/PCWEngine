"""Locate the native ``pcw-headless`` binary (shared by pure-Python helpers and tests).

Kept Qt-free so tests and headless scripts can import it without pulling in PySide6.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def locate_engine_exe(override: Optional[str | Path] = None, root: Optional[Path] = None) -> Path:
    root = Path(root) if root is not None else repo_root()
    if override:
        path = Path(override)
        if not path.exists():
            raise FileNotFoundError(f"指定的 pcw-headless 不存在：{path}")
        return path
    suffix = ".exe" if sys.platform.startswith("win") else ""
    for rel in (("target", "release"), ("target", "debug")):
        c = root.joinpath(*rel) / f"pcw-headless{suffix}"
        if c.exists():
            return c
    raise FileNotFoundError("未找到 pcw-headless，请先执行：cargo build --release -p pcw-headless")