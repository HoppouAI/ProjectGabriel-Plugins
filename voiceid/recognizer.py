"""Voice fingerprinting on AntSpeaker MECT embeddings, with saved clips so a model swap can re-fingerprint everyone."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import threading
import time
import wave
from pathlib import Path
from typing import Any

import numpy as np

from .encoder import SAMPLE_RATE, SpeakerEncoder
from .legacy import LegacyVoices, is_current_store

logger = logging.getLogger(__name__)

STORE_VERSION = 2
FRAME = 320  # 20ms at 16k


GAP_FRAMES = 35  # a pause this long (~0.7s) usually means the next person is talking, commas run ~0.4s
SAME_SPEAKER_HALVES = 0.33  # 1s halves score lower than full clips, one speaker bottomed out ~0.36 in testing


def _speech_only(wav: np.ndarray, last_utterance: bool = False) -> np.ndarray:
    """Drops silent 20ms frames, optionally keeping only the newest utterance so two speakers dont get blended."""
    n = wav.size // FRAME
    if n == 0:
        return wav[:0]
    frames = wav[: n * FRAME].reshape(n, FRAME)
    db = 10.0 * np.log10(np.mean(frames * frames, axis=1) + 1e-10)
    gate = max(-50.0, float(db.max()) - 30.0)
    voiced = db >= gate
    if last_utterance and voiced.any():
        end = int(np.nonzero(voiced)[0][-1])
        start, quiet = end, 0
        for i in range(end, -1, -1):
            if voiced[i]:
                start, quiet = i, 0
            else:
                quiet += 1
                if quiet >= GAP_FRAMES:
                    break
        voiced[:start] = False
    return frames[voiced].reshape(-1)


def _clip_dir_name(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_")[:40] or "voice"
    return f"{slug}_{hashlib.sha1(name.encode('utf-8')).hexdigest()[:8]}"


class VoiceRecognizer:
    def __init__(
        self,
        data_dir: Path,
        buffer_seconds: float = 6.0,
        min_audio_seconds: float = 1.5,
        similarity_threshold: float = 0.5,
        model: str = "mect_b2_vb2",
        device: str = "auto",
        keep_clips: bool = True,
        max_clips: int = 6,
        migrate: bool = True,
        legacy_threshold: float = 0.8,
        migrate_samples: int = 3,
    ):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.buffer_seconds = float(buffer_seconds)
        self.min_audio_seconds = float(min_audio_seconds)
        self.similarity_threshold = float(similarity_threshold)
        self.keep_clips = bool(keep_clips)
        self.max_clips = max(1, int(max_clips))
        self.migrate = bool(migrate)
        self.legacy_threshold = float(legacy_threshold)
        self.migrate_samples = max(1, int(migrate_samples))

        self.encoder = SpeakerEncoder(model, self.data_dir / "model", device)

        self._ring = np.zeros(int(self.buffer_seconds * SAMPLE_RATE), dtype=np.int16)
        self._ring_pos = 0
        self._ring_fill = 0
        self._buf_lock = threading.Lock()
        self._last_chunk_at = 0.0
        self._fresh_speech = 0

        self._lock = threading.RLock()
        # name -> {"embedding", "created_at", "updated_at", "sample_count", "clip_dir", "migrated"}
        self._voices: dict[str, dict[str, Any]] = {}
        self._voices_path = self.data_dir / "voices.npz"
        self._meta_path = self.data_dir / "voices.json"
        self._clips_root = self.data_dir / "clips"
        self._needs_reembed = False
        self._load_error_logged = False

        self.legacy = LegacyVoices(self.data_dir)
        self._load()

    # ---- audio intake ----

    def feed_audio(self, data: bytes, sample_rate: int):
        if not data:
            return
        samples = np.frombuffer(data, dtype=np.int16)
        if samples.size == 0:
            return
        if sample_rate != SAMPLE_RATE:
            new_len = int(samples.size * SAMPLE_RATE / float(sample_rate))
            if new_len <= 0:
                return
            samples = np.interp(np.linspace(0, samples.size - 1, new_len), np.arange(samples.size), samples).astype(np.int16)
        rms = float(np.sqrt(np.mean(samples.astype(np.float32) ** 2))) / 32768.0
        with self._buf_lock:
            n = samples.size
            size = self._ring.size
            if n >= size:
                self._ring[:] = samples[-size:]
                self._ring_pos = 0
                self._ring_fill = size
            else:
                end = self._ring_pos + n
                if end <= size:
                    self._ring[self._ring_pos:end] = samples
                else:
                    cut = size - self._ring_pos
                    self._ring[self._ring_pos:] = samples[:cut]
                    self._ring[: n - cut] = samples[cut:]
                self._ring_pos = end % size
                self._ring_fill = min(size, self._ring_fill + n)
            self._last_chunk_at = time.time()
            # rough count of talking time since the last migration look, about -40 dBFS and up
            if rms > 0.01:
                self._fresh_speech += n

    def _snapshot(self) -> np.ndarray:
        with self._buf_lock:
            if self._ring_fill < self._ring.size:
                arr = self._ring[: self._ring_fill].copy()
            else:
                arr = np.concatenate([self._ring[self._ring_pos:], self._ring[: self._ring_pos]])
        return arr.astype(np.float32) / 32768.0

    def _current_speech(self) -> np.ndarray | None:
        wav = self._snapshot()
        if wav.size < int(self.min_audio_seconds * SAMPLE_RATE):
            return None
        speech = _speech_only(wav, last_utterance=True)
        if speech.size < int(self.min_audio_seconds * SAMPLE_RATE * 0.5):
            return None
        return speech

    def _one_speaker(self, wav: np.ndarray) -> bool:
        """Halves of the clip have to sound like the same person before it gets saved under a name."""
        if wav.size < 2 * SAMPLE_RATE:
            return True
        half = wav.size // 2
        a, b = self.encoder.embed(wav[:half]), self.encoder.embed(wav[half:])
        return float(a @ b) >= SAME_SPEAKER_HALVES

    # ---- matching ----

    def _scores(self, emb: np.ndarray) -> list[tuple[float, str]]:
        out = []
        for name, rec in self._voices.items():
            ref = rec["embedding"]
            n = float(np.linalg.norm(ref))
            out.append((float(ref @ emb) / n if n else 0.0, name))
        out.sort(reverse=True)
        return out

    def _add_sample(self, name: str, emb: np.ndarray, wav: np.ndarray | None, migrated: bool = False) -> dict:
        now = time.time()
        rec = self._voices.get(name)
        if rec is None:
            rec = {"embedding": emb.copy(), "created_at": now, "updated_at": now, "sample_count": 1,
                   "clip_dir": _clip_dir_name(name), "migrated": migrated}
            self._voices[name] = rec
        else:
            count = int(rec["sample_count"])
            rec["embedding"] = ((rec["embedding"] * count + emb) / (count + 1)).astype(np.float32)
            rec["sample_count"] = count + 1
            rec["updated_at"] = now
        if wav is not None and self.keep_clips:
            self._write_clip(rec, wav)
        return rec

    def _write_clip(self, rec: dict, wav: np.ndarray):
        d = self._clips_root / rec["clip_dir"]
        try:
            d.mkdir(parents=True, exist_ok=True)
            pcm = (np.clip(wav, -1.0, 1.0) * 32767.0).astype(np.int16)
            with wave.open(str(d / f"{int(time.time() * 1000)}.wav"), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(SAMPLE_RATE)
                w.writeframes(pcm.tobytes())
            clips = sorted(d.glob("*.wav"))
            for old in clips[: max(0, len(clips) - self.max_clips)]:
                old.unlink(missing_ok=True)
        except Exception as e:
            logger.warning(f"voiceid: could not save voice clip: {e}")

    @staticmethod
    def _read_clip(path: Path) -> np.ndarray | None:
        try:
            with wave.open(str(path), "rb") as w:
                if w.getframerate() != SAMPLE_RATE or w.getsampwidth() != 2 or w.getnchannels() != 1:
                    return None
                return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        except Exception:
            return None

    def _try_legacy(self, wav: np.ndarray, emb: np.ndarray) -> tuple[str | None, float]:
        """Recognizes someone by their old fingerprint and moves them onto the new model."""
        if not self.migrate or not self.legacy.migratable():
            return None, 0.0
        name, score = self.legacy.match(wav, self.legacy_threshold, 0.05)
        if name is None or not self._one_speaker(wav):
            return None, score
        # dont let an old fingerprint relabel someone the new model already knows as someone else
        for s, other in self._scores(emb)[:1]:
            if other != name and s >= self.similarity_threshold:
                return None, score
        rec = self._add_sample(name, emb, wav, migrated=True)
        self.legacy.pending[name]["hits"] += 1
        if rec["sample_count"] >= self.migrate_samples:
            self.legacy.drop(name)
            logger.info(f"voiceid: {name} is fully moved onto the new voice model")
        else:
            self.legacy.save()
            logger.info(f"voiceid: heard {name} via their old fingerprint, migrating ({rec['sample_count']}/{self.migrate_samples})")
        self._save()
        return name, score

    # ---- public api ----

    def save_voice(self, username: str) -> dict:
        username = (username or "").strip()
        if not username:
            return {"ok": False, "error": "username is empty"}
        wav = self._current_speech()
        if wav is None:
            return {"ok": False, "error": (f"not enough recent speech in the buffer (need at least {self.min_audio_seconds:.1f}s). "
                                           "Ask them to keep talking for a moment then try again.")}
        if not self._one_speaker(wav):
            return {"ok": False, "error": ("that audio sounds like more than one person talking. Wait until only "
                                           f"{username} is speaking for a couple of seconds, then try again.")}
        emb = self.encoder.embed(wav)
        with self._lock:
            if self._needs_reembed:
                self._reembed_from_clips()
            existed = username in self._voices
            rec = self._add_sample(username, emb, wav)
            if self.legacy.drop(username):
                rec["migrated"] = False
            self._save()
            return {"ok": True, "action": "updated" if existed else "saved", "username": username,
                    "sample_count": rec["sample_count"]}

    def identify_current(self) -> dict:
        with self._lock:
            known = bool(self._voices) or bool(self.legacy.pending)
        if not known:
            return {"username": "unknown", "confidence": 0.0, "reason": (
                "no voices have been saved yet. Look at the vision context to figure out who is speaking, "
                "or just ask their name and then call saveVoice.")}
        wav = self._current_speech()
        if wav is None:
            return {"username": "unknown", "confidence": 0.0, "reason": (
                f"not enough recent speech (need ~{self.min_audio_seconds:.1f}s). Wait for them to talk a bit more then try again.")}
        emb = self.encoder.embed(wav)
        with self._lock:
            if self._needs_reembed:
                self._reembed_from_clips()
            scores = self._scores(emb)
            if scores and scores[0][0] >= self.similarity_threshold:
                return {"username": scores[0][1], "confidence": round(scores[0][0], 4), "threshold": self.similarity_threshold}
            name, old_score = self._try_legacy(wav, emb)
            if name is not None:
                return {"username": name, "confidence": round(old_score, 4), "source": "old fingerprint",
                        "note": "recognized from a fingerprint saved with the previous voice model, it was just updated to the new one"}
            out = {"username": "unknown", "confidence": round(max(0.0, scores[0][0]), 4) if scores else 0.0,
                   "threshold": self.similarity_threshold,
                   "reason": ("voice does not match any saved profile above the similarity threshold. Look at the vision/image "
                              "context to figure out who is speaking, or ask their name and call saveVoice to remember them for next time.")}
            if scores:
                out["best_guess"] = scores[0][1]
            stuck = self.legacy.stuck()
            if stuck:
                out["needs_resave"] = stuck
                out["reason"] += (" These people were saved with an older voice model and wont be recognized until you "
                                  "call saveVoice for them again: " + ", ".join(stuck))
            return out

    def list_voices(self) -> list[dict]:
        with self._lock:
            out = [{"username": n, "created_at": r.get("created_at"), "updated_at": r.get("updated_at"),
                    "sample_count": int(r.get("sample_count", 1))} for n, r in self._voices.items()]
            stuck = set(self.legacy.stuck())
            for n, r in self.legacy.pending.items():
                if n in self._voices:
                    continue
                out.append({"username": n, "created_at": r.get("created_at"), "sample_count": 0,
                            "status": "needs saveVoice again (old model)" if n in stuck
                            else "old fingerprint, moves to the new model next time they talk"})
            return out

    def forget_voice(self, username: str) -> dict:
        with self._lock:
            rec = self._voices.pop(username, None)
            dropped = self.legacy.drop(username)
            if rec is None and not dropped:
                return {"ok": False, "error": f"no saved voice named '{username}'"}
            if rec is not None:
                shutil.rmtree(self._clips_root / rec["clip_dir"], ignore_errors=True)
                self._save()
            return {"ok": True, "removed": username}

    def rename_voice(self, old_name: str, new_name: str) -> dict:
        new_name = (new_name or "").strip()
        with self._lock:
            if old_name not in self._voices and old_name not in self.legacy.pending:
                return {"ok": False, "error": f"no saved voice named '{old_name}'"}
            if not new_name:
                return {"ok": False, "error": "new name is empty"}
            if new_name != old_name and (new_name in self._voices or new_name in self.legacy.pending):
                return {"ok": False, "error": f"'{new_name}' already exists"}
            if old_name in self._voices:
                self._voices[new_name] = self._voices.pop(old_name)
                self._save()
            self.legacy.rename(old_name, new_name)
            return {"ok": True, "renamed_from": old_name, "renamed_to": new_name}

    def voice_count(self) -> int:
        return len(self._voices) + len([n for n in self.legacy.pending if n not in self._voices])

    # ---- background upkeep ----

    def maintain(self):
        """Periodic worker: loads the model (first run downloads it), re-fingerprints after a model swap, migrates old voices."""
        try:
            self.encoder.load()
        except Exception as e:
            if not self._load_error_logged:
                logger.error(f"voiceid: model unavailable, will keep retrying: {e}")
                self._load_error_logged = True
            return
        self._load_error_logged = False
        if self._needs_reembed:
            self._reembed_from_clips()
        if not (self.migrate and self.legacy.migratable() and self.legacy.resemblyzer_available()):
            return
        with self._buf_lock:
            fresh = self._fresh_speech
            recent = time.time() - self._last_chunk_at < 1.5
        if not recent or fresh < int(self.min_audio_seconds * SAMPLE_RATE):
            return
        with self._buf_lock:
            self._fresh_speech = 0
        wav = self._current_speech()
        if wav is None:
            return
        emb = self.encoder.embed(wav)
        with self._lock:
            self._try_legacy(wav, emb)

    def _reembed_from_clips(self):
        with self._lock:
            redone, lost = 0, []
            for name, rec in list(self._voices.items()):
                embs = []
                for p in sorted((self._clips_root / rec["clip_dir"]).glob("*.wav")):
                    wav = self._read_clip(p)
                    if wav is not None and wav.size >= SAMPLE_RATE // 2:
                        embs.append(self.encoder.embed(wav))
                if embs:
                    rec["embedding"] = np.mean(np.stack(embs), axis=0).astype(np.float32)
                    rec["sample_count"] = len(embs)
                    redone += 1
                else:
                    lost.append(name)
            for name in lost:
                rec = self._voices.pop(name)
                self.legacy.pending[name] = {"embedding": rec["embedding"], "kind": "unknown",
                                             "created_at": rec.get("created_at") or 0.0, "hits": 0}
            if lost:
                self.legacy.save()
            self._needs_reembed = False
            self._save()
        logger.info(f"voiceid: re-fingerprinted {redone} voice(s) from saved clips for {self.encoder.name}"
                    + (f", {len(lost)} had no clips and need saveVoice again" if lost else ""))

    # ---- persistence ----

    def _load(self):
        if not self._meta_path.exists() and not self._voices_path.exists():
            if any(self.data_dir.glob("voices.npz.legacy*")):
                self.legacy.absorb_old_files(self._voices_path, self._meta_path, set())
            return
        if not is_current_store(self._meta_path, self.encoder.name):
            if self._load_store(require_model=None):
                # same format, different model: clips let us redo every fingerprint
                self._needs_reembed = True
                logger.info(f"voiceid: saved voices came from a different model, re-fingerprinting from clips on {self.encoder.name}")
                return
            n = self.legacy.absorb_old_files(self._voices_path, self._meta_path, set())
            logger.info(f"voiceid: found {n} voice(s) from the old voice model, moving them over as people talk")
            return
        self._load_store(require_model=self.encoder.name)

    def _load_store(self, require_model: str | None) -> bool:
        """Loads a version 2 store, returns False when the files are an older format."""
        try:
            meta = json.loads(self._meta_path.read_text(encoding="utf-8"))
            if not isinstance(meta, dict) or not isinstance(meta.get("store"), dict) or meta["store"].get("version") != STORE_VERSION:
                return False
            if require_model and meta["store"].get("model") != require_model:
                return False
            with np.load(self._voices_path, allow_pickle=False) as f:
                names = [str(n) for n in f["names"]]
                embs = np.asarray(f["embeddings"], dtype=np.float32)
            for i, name in enumerate(names):
                m = meta.get("voices", {}).get(name, {})
                self._voices[name] = {
                    "embedding": embs[i],
                    "created_at": float(m.get("created_at") or 0.0),
                    "updated_at": float(m.get("updated_at") or 0.0),
                    "sample_count": int(m.get("sample_count") or 1),
                    "clip_dir": m.get("clip_dir") or _clip_dir_name(name),
                    "migrated": bool(m.get("migrated")),
                }
            logger.info(f"voiceid: loaded {len(self._voices)} saved voice(s)")
            return True
        except Exception as e:
            logger.warning(f"voiceid: failed to load saved voices: {e}")
            return False

    def _save(self):
        try:
            if not self._voices:
                for p in (self._voices_path, self._meta_path):
                    p.unlink(missing_ok=True)
                return
            names = list(self._voices)
            embs = np.stack([self._voices[n]["embedding"] for n in names]).astype(np.float32)
            tmp = self._voices_path.with_name("voices.tmp.npz")
            np.savez(tmp, names=np.array(names), embeddings=embs)
            tmp.replace(self._voices_path)
            meta = {
                "store": {"version": STORE_VERSION, "model": self.encoder.name},
                "voices": {n: {k: self._voices[n][k] for k in ("created_at", "updated_at", "sample_count", "clip_dir", "migrated")}
                           for n in names},
            }
            tmpj = self._meta_path.with_suffix(".json.tmp")
            tmpj.write_text(json.dumps(meta, indent=2), encoding="utf-8")
            tmpj.replace(self._meta_path)
        except Exception as e:
            logger.error(f"voiceid: failed to save voices: {e}")
