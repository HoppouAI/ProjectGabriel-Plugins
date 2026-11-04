"""AntSpeaker MECT speaker encoder: first run download, sha256 check, embeddings."""
from __future__ import annotations

import hashlib
import logging
import threading
import urllib.request
from pathlib import Path

import numpy as np

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
HF_REPO = "AntResearch/AntSpeaker"
# pinned so a re-uploaded checkpoint can never silently change every saved fingerprint
HF_REVISION = "7384b15a8e7c8bb546a98fa83bdf578a041169c4"

MODELS = {
    "mect_b2_vb2": {"file": "mect_b2_vb2.pt", "size": 45579637,
                    "sha256": "e44fae4ceaf1d384d581af949addc238c8fa8b61c22515ad95de1f8cb9ef1791"},
    "mect_b2_vc2": {"file": "mect_b2_vc2.pt", "size": 45579637,
                    "sha256": "e154d0b00a94c9790ab2d5bfdf713f9f4f7c0fa234cda263629eee0a8712088d"},
    "mect_a1_vc2": {"file": "mect_a1_vc2.pt", "size": 18887989,
                    "sha256": "47204598935244ef3dc5ff23af66c9d5ab31506fad2817635afd2cca9801d67e"},
}
DEFAULT_MODEL = "mect_b2_vb2"


def model_url(name: str) -> str:
    return f"https://huggingface.co/{HF_REPO}/resolve/{HF_REVISION}/{MODELS[name]['file']}"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def ensure_checkpoint(name: str, model_dir: Path) -> Path:
    """Downloads the checkpoint once, returns its path. Raises on a bad download."""
    spec = MODELS[name]
    model_dir.mkdir(parents=True, exist_ok=True)
    dest = model_dir / spec["file"]
    if dest.exists() and dest.stat().st_size == spec["size"]:
        return dest
    part = dest.with_suffix(dest.suffix + ".part")
    url = model_url(name)
    logger.info(f"voiceid: downloading {spec['file']} ({spec['size'] / 1e6:.0f} MB) from huggingface, first run only")
    req = urllib.request.Request(url, headers={"User-Agent": "ProjectGabriel-voiceid"})
    h = hashlib.sha256()
    got = 0
    with urllib.request.urlopen(req, timeout=60) as resp, open(part, "wb") as out:
        while True:
            block = resp.read(1 << 20)
            if not block:
                break
            out.write(block)
            h.update(block)
            got += len(block)
    if got != spec["size"] or h.hexdigest() != spec["sha256"]:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"voiceid: {spec['file']} failed its checksum, download was corrupted or changed upstream")
    part.replace(dest)
    logger.info(f"voiceid: saved {dest}")
    return dest


class SpeakerEncoder:
    """Lazy MECT encoder, embed() takes 16k mono float32 and returns an l2 normalized vector."""

    def __init__(self, name: str, model_dir: Path, device: str = "cpu"):
        if name not in MODELS:
            raise ValueError(f"unknown voiceid model '{name}', pick one of {', '.join(MODELS)}")
        self.name = name
        self.model_dir = Path(model_dir)
        self.device_pref = device
        self._model = None
        self._feat = None
        self._device = None
        self._lock = threading.Lock()
        self.error: str | None = None

    @property
    def ready(self) -> bool:
        return self._model is not None

    def load(self):
        if self._model is not None:
            return self
        with self._lock:
            if self._model is not None:
                return self
            try:
                self._load_locked()
                self.error = None
            except Exception as e:
                self.error = str(e)
                raise
        return self

    def _load_locked(self):
        import torch
        from .antspeaker.utils.registry import create_model
        from .antspeaker import models as _models  # noqa: F401  registers the model classes

        path = ensure_checkpoint(self.name, self.model_dir)
        ckpt = torch.load(path, map_location="cpu", weights_only=True)
        model = create_model(ckpt["config"]["model"])
        missing, unexpected = model.load_state_dict(ckpt["model"], strict=False)
        if missing or unexpected:
            raise RuntimeError(f"voiceid: checkpoint does not match the model code (missing {len(missing)}, unexpected {len(unexpected)})")
        dev = self.device_pref
        if dev == "auto":
            dev = "cuda" if torch.cuda.is_available() else "cpu"
        elif dev == "cuda" and not torch.cuda.is_available():
            dev = "cpu"
        model.to(dev).eval()
        self._feat = dict(ckpt["config"]["feature"])
        if int(self._feat.get("sampling_rate", SAMPLE_RATE)) != SAMPLE_RATE:
            raise RuntimeError(f"voiceid: model expects {self._feat['sampling_rate']} Hz audio")
        self._device = dev
        self._model = model
        logger.info(f"voiceid: {self.name} loaded on {dev}")

    @property
    def dim(self) -> int:
        self.load()
        return int(self._model.embed_dim)

    def embed(self, wav: np.ndarray) -> np.ndarray:
        import torch
        from .fbank import kaldi_fbank

        self.load()
        x = torch.from_numpy(np.ascontiguousarray(wav, dtype=np.float32))
        feats = kaldi_fbank(
            x * 32768.0,
            num_mel_bins=int(self._feat["num_mel_bins"]),
            frame_length_ms=float(self._feat["frame_length"]),
            frame_shift_ms=float(self._feat["frame_shift"]),
            sample_rate=SAMPLE_RATE,
        )
        feats = feats.T.unsqueeze(0).to(self._device)
        with self._lock, torch.inference_mode():
            emb = self._model(feats)[0].float().cpu().numpy()
        n = float(np.linalg.norm(emb))
        return (emb / n if n > 0 else emb).astype(np.float32)
