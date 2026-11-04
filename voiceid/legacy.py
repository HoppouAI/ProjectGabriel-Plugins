"""Old fingerprint stores (Resemblyzer, the ECAPA branch) and the live migration matcher."""
from __future__ import annotations

import importlib.util
import json
import logging
import shutil
import threading
import time
from pathlib import Path

import numpy as np

logger = logging.getLogger(__name__)

RESEMBLYZER = "resemblyzer"
UNKNOWN = "unknown"
PENDING_NPZ = "voices_legacy.npz"
PENDING_JSON = "voices_legacy.json"


def _kind_for_dim(dim: int) -> str:
    return RESEMBLYZER if dim == 256 else UNKNOWN


def _read_npz(npz: Path, meta_path: Path | None) -> dict[str, dict]:
    """Reads an old names/embeddings store, rows that share a name get averaged."""
    out: dict[str, dict] = {}
    with np.load(npz, allow_pickle=False) as f:
        names = [str(n) for n in f["names"]]
        embs = np.asarray(f["embeddings"], dtype=np.float32)
    meta = {}
    if meta_path is not None and meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8")) or {}
        except Exception:
            meta = {}
    if isinstance(meta.get("voices"), dict):
        meta = meta["voices"]
    rows: dict[str, list] = {}
    for name, emb in zip(names, embs):
        rows.setdefault(name, []).append(emb)
    for name, vecs in rows.items():
        m = meta.get(name, {}) if isinstance(meta.get(name), dict) else {}
        out[name] = {
            "embedding": np.mean(np.stack(vecs), axis=0).astype(np.float32),
            "kind": _kind_for_dim(int(vecs[0].shape[-1])),
            "created_at": float(m.get("created_at") or 0.0),
            "hits": 0,
        }
    return out


def is_current_store(meta_path: Path, model: str) -> bool:
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        return False
    return isinstance(meta, dict) and isinstance(meta.get("store"), dict) and meta["store"].get("model") == model


class LegacyVoices:
    """Voices saved by an older model, kept until each person is heard again or re-saved."""

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.pending: dict[str, dict] = {}
        self._encoder = None
        self._encoder_lock = threading.Lock()
        self._encoder_failed = False
        self._load()

    # ---- disk ----

    def _load(self):
        npz = self.data_dir / PENDING_NPZ
        if not npz.exists():
            return
        try:
            with np.load(npz, allow_pickle=False) as f:
                names = [str(n) for n in f["names"]]
                embs = np.asarray(f["embeddings"], dtype=np.float32)
                kinds = [str(k) for k in f["kinds"]]
            meta = {}
            mp = self.data_dir / PENDING_JSON
            if mp.exists():
                meta = json.loads(mp.read_text(encoding="utf-8")) or {}
            for name, emb, kind in zip(names, embs, kinds):
                m = meta.get(name, {})
                self.pending[name] = {"embedding": emb, "kind": kind,
                                      "created_at": float(m.get("created_at") or 0.0), "hits": int(m.get("hits") or 0)}
        except Exception as e:
            logger.warning(f"voiceid: could not read old voices waiting for migration: {e}")

    def save(self):
        npz = self.data_dir / PENDING_NPZ
        mp = self.data_dir / PENDING_JSON
        if not self.pending:
            for p in (npz, mp):
                p.unlink(missing_ok=True)
            return
        names = list(self.pending)
        # mixed dims cant stack, pad shorter rows with zeros and keep the real dim per kind
        width = max(v["embedding"].shape[-1] for v in self.pending.values())
        embs = np.zeros((len(names), width), dtype=np.float32)
        for i, n in enumerate(names):
            e = self.pending[n]["embedding"]
            embs[i, : e.shape[-1]] = e
        np.savez(npz, names=np.array(names), embeddings=embs, kinds=np.array([self.pending[n]["kind"] for n in names]))
        mp.write_text(json.dumps({n: {"created_at": self.pending[n]["created_at"], "hits": self.pending[n]["hits"],
                                      "kind": self.pending[n]["kind"]} for n in names}, indent=2), encoding="utf-8")

    def absorb_old_files(self, voices_npz: Path, voices_json: Path, keep: set[str]) -> int:
        """Moves an old format voices.npz (plus any .legacy* leftovers) into the pending set, returns how many were added."""
        sources = []
        if voices_npz.exists():
            sources.append((voices_npz, voices_json))
        for p in sorted(self.data_dir.glob("voices.npz.legacy*")):
            sources.append((p, self.data_dir / p.name.replace("voices.npz", "voices.json")))
        added = 0
        for npz, meta in sources:
            try:
                found = _read_npz(npz, meta)
            except Exception as e:
                logger.warning(f"voiceid: could not read old store {npz.name}: {e}")
                continue
            for name, rec in found.items():
                if name in keep or name in self.pending:
                    continue
                self.pending[name] = rec
                added += 1
        backup = self.data_dir / "old_stores"
        backup.mkdir(exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for npz, meta in sources:
            for p in (npz, meta):
                if p.exists():
                    shutil.move(str(p), str(backup / f"{stamp}_{p.name}"))
        self.save()
        return added

    # ---- matching ----

    def migratable(self) -> list[str]:
        return [n for n, v in self.pending.items() if v["kind"] == RESEMBLYZER]

    def stuck(self) -> list[str]:
        """Names that cant be matched anymore and need a fresh saveVoice."""
        if self.resemblyzer_available():
            return [n for n, v in self.pending.items() if v["kind"] != RESEMBLYZER]
        return list(self.pending)

    @staticmethod
    def resemblyzer_available() -> bool:
        return importlib.util.find_spec("resemblyzer") is not None

    def _ensure_encoder(self):
        if self._encoder is not None or self._encoder_failed:
            return self._encoder
        with self._encoder_lock:
            if self._encoder is None and not self._encoder_failed:
                try:
                    from resemblyzer import VoiceEncoder  # type: ignore
                    self._encoder = VoiceEncoder(device="cpu", verbose=False)
                except Exception as e:
                    self._encoder_failed = True
                    logger.warning(f"voiceid: resemblyzer would not load, old voices cant migrate on their own: {e}")
        return self._encoder

    def match(self, wav: np.ndarray, threshold: float, margin: float) -> tuple[str | None, float]:
        """Best old fingerprint for this audio, only when it clearly beats the runner up."""
        names = self.migratable()
        if not names:
            return None, 0.0
        enc = self._ensure_encoder()
        if enc is None:
            return None, 0.0
        try:
            from resemblyzer import preprocess_wav  # type: ignore
            w = preprocess_wav(wav, source_sr=16000)
            if w.size < 16000 * 0.75:
                return None, 0.0
            emb = np.asarray(enc.embed_utterance(w), dtype=np.float32)
        except Exception as e:
            logger.debug(f"voiceid: old model embed failed: {e}")
            return None, 0.0
        scores = []
        for n in names:
            ref = self.pending[n]["embedding"]
            d = float(np.linalg.norm(ref) * np.linalg.norm(emb))
            scores.append((float(ref @ emb) / d if d else 0.0, n))
        scores.sort(reverse=True)
        best, name = scores[0]
        second = scores[1][0] if len(scores) > 1 else -1.0
        if best >= threshold and best - second >= margin:
            return name, best
        return None, best

    def drop(self, name: str) -> bool:
        if self.pending.pop(name, None) is not None:
            self.save()
            return True
        return False

    def rename(self, old: str, new: str) -> bool:
        if old not in self.pending:
            return False
        self.pending[new] = self.pending.pop(old)
        self.save()
        return True
