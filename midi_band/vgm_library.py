"""Folder of .vgm / .vgz rips for vgm band mode, with cached GD3 tags and channel usage."""
from __future__ import annotations

import gzip
import logging
import re
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import genesis

logger = logging.getLogger(__name__)

VGM_EXT = {".vgm", ".vgz"}


def is_vgm_name(name: str) -> bool:
    return Path(str(name or "")).suffix.lower() in VGM_EXT


def strip_vgm_ext(name: str) -> str:
    return name[:-4] if is_vgm_name(name) else name


def compressed(data: bytes) -> bytes:
    """vgz bytes for the wire, plain vgm files are mostly zeros and shrink a lot."""
    if data[:2] == b"\x1f\x8b":
        return data
    return gzip.compress(data, compresslevel=6)


def song_duration(info: dict, loops: int, fade: float) -> Tuple[float, bool]:
    """How long a song plays for a loop count, and whether it never ends."""
    total = float(info.get("total") or 0.0)
    loop_len = float(info.get("loop_length") or 0.0)
    if loop_len <= 0:
        return total, False
    if loops <= 0:
        return 0.0, True
    intro = max(0.0, total - loop_len)
    return intro + loop_len * loops + max(0.0, fade), False


def tracks_for(info: dict) -> List[dict]:
    """One assignable track per chip channel, unused ones get note_count 0 so the board hides them."""
    usage = list(info.get("usage") or [])
    total = float(info.get("total") or 0.0)
    out = []
    for i, ch in enumerate(genesis.CHANNELS):
        label = genesis.CHANNEL_LABELS[i]
        out.append({
            "index": i,
            "name": ch,
            "display_label": label,
            "instrument": label,
            "note_count": int(usage[i]) if i < len(usage) else 0,
            "duration": total,
            "channel": None,
            "channels": [],
        })
    return out


class VgmLibrary:
    def __init__(self, root: Path):
        self.root = Path(root)
        self._cache: Dict[str, tuple] = {}
        self._lock = threading.Lock()

    def _files(self) -> List[Path]:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            return sorted(p for p in self.root.iterdir() if p.is_file() and p.suffix.lower() in VGM_EXT)
        except Exception as e:
            logger.warning(f"midi_band: vgm library scan failed: {e}")
            return []

    def path(self, name: str) -> Optional[Path]:
        safe = Path(str(name or "")).name
        if not safe or not is_vgm_name(safe):
            return None
        p = self.root / safe
        return p if p.exists() else None

    def info(self, name: str) -> Optional[dict]:
        p = self.path(name)
        if p is None:
            return None
        try:
            st = p.stat()
        except OSError:
            return None
        key = (st.st_mtime_ns, st.st_size)
        with self._lock:
            hit = self._cache.get(p.name)
            if hit and hit[0] == key:
                return hit[1]
        try:
            info = genesis.vgm_info(p.read_bytes()) or {}
        except Exception as e:
            logger.warning(f"midi_band: vgm info failed for {p.name}: {e}")
            info = {}
        with self._lock:
            self._cache[p.name] = (key, info)
        return info

    def list_songs(self) -> List[dict]:
        out = []
        for p in self._files():
            info = self.info(p.name) or {}
            try:
                size = p.stat().st_size
            except OSError:
                size = 0
            out.append({
                "name": p.name,
                "size": size,
                "title": info.get("title") or "",
                "game": info.get("game") or "",
                "author": info.get("author") or "",
                "total": float(info.get("total") or 0.0),
                "loops": float(info.get("loop_length") or 0.0) > 0,
            })
        return out

    def find(self, query: str) -> Optional[Path]:
        q = str(query or "").strip().lower()
        if not q:
            return None
        files = self._files()
        for p in files:
            if p.name.lower() == q:
                return p
        for p in files:
            if strip_vgm_ext(p.name).lower() == q:
                return p
        for p in files:
            info = self.info(p.name) or {}
            if str(info.get("title") or "").lower() == q:
                return p
        for p in files:
            info = self.info(p.name) or {}
            hay = f"{p.name} {info.get('title') or ''} {info.get('game') or ''}".lower()
            if q in hay:
                return p
        return None

    def add(self, filename: str, data: bytes) -> dict:
        name = Path(str(filename or "")).name.strip()
        if not name or re.search(r"[\x00-\x1f<>:\"|?*]", name) or not is_vgm_name(name):
            return {"result": "error", "message": "only .vgm and .vgz files"}
        try:
            head = gzip.decompress(data)[:4] if data[:2] == b"\x1f\x8b" else data[:4]
        except Exception:
            head = b""
        if head != b"Vgm ":
            return {"result": "error", "message": f"{name} is not a vgm file"}
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / name).write_bytes(data)
        info = self.info(name) or {}
        return {"result": "ok", "name": name, "size": len(data), "title": info.get("title") or ""}

    def delete(self, name: str) -> dict:
        p = self.path(name)
        if p is None:
            return {"result": "error", "message": "not found"}
        p.unlink()
        with self._lock:
            self._cache.pop(p.name, None)
        return {"result": "ok", "deleted": p.name}
