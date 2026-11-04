"""Kaldi style log mel filterbank in plain torch, matches torchaudio.compliance.kaldi.fbank for the settings MECT uses."""
from __future__ import annotations

import math

import torch
import torch.nn.functional as F

_banks: dict = {}


def _mel(f):
    return 1127.0 * torch.log(1.0 + f / 700.0)


def _mel_banks(num_bins: int, padded: int, sample_rate: int, low_freq: float = 20.0) -> torch.Tensor:
    key = (num_bins, padded, sample_rate, low_freq)
    if key in _banks:
        return _banks[key]
    nyquist = 0.5 * sample_rate
    bin_width = sample_rate / padded
    mel_low = 1127.0 * math.log(1.0 + low_freq / 700.0)
    mel_high = 1127.0 * math.log(1.0 + nyquist / 700.0)
    delta = (mel_high - mel_low) / (num_bins + 1)
    b = torch.arange(num_bins, dtype=torch.float32).unsqueeze(1)
    left = mel_low + b * delta
    center = mel_low + (b + 1.0) * delta
    right = mel_low + (b + 2.0) * delta
    mel = _mel(bin_width * torch.arange(padded // 2, dtype=torch.float32)).unsqueeze(0)
    up = (mel - left) / (center - left)
    down = (right - mel) / (right - center)
    banks = torch.clamp(torch.minimum(up, down), min=0.0)
    banks = F.pad(banks, (0, 1))
    _banks[key] = banks
    return banks


def kaldi_fbank(wav: torch.Tensor, num_mel_bins: int = 80, frame_length_ms: float = 25.0,
                frame_shift_ms: float = 10.0, sample_rate: int = 16000) -> torch.Tensor:
    """wav is 1d float scaled like int16 samples, returns (frames, num_mel_bins)."""
    wav = wav.reshape(-1).float()
    size = int(sample_rate * frame_length_ms * 0.001)
    shift = int(sample_rate * frame_shift_ms * 0.001)
    if wav.numel() < size:
        return torch.empty(0, num_mel_bins)
    frames = wav.unfold(0, size, shift)
    frames = frames - frames.mean(dim=1, keepdim=True)
    prev = F.pad(frames.unsqueeze(0), (1, 0), mode="replicate").squeeze(0)[:, :-1]
    frames = frames - 0.97 * prev
    frames = frames * torch.hamming_window(size, periodic=False, alpha=0.54, beta=0.46)
    padded = 1 << (size - 1).bit_length()
    frames = F.pad(frames, (0, padded - size))
    power = torch.fft.rfft(frames).abs().pow(2.0)
    mel = power @ _mel_banks(num_mel_bins, padded, sample_rate).T
    return torch.clamp(mel, min=torch.finfo(torch.float32).eps).log()
