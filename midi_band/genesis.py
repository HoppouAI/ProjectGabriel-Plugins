"""Realtime Genesis chip player (vgm or fm bank midi) with the same transport as MidiPlayer, no Gabriel imports."""
from __future__ import annotations

import ctypes
import json
import logging
import os
import platform
import threading
import time
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)

NATIVE_DIR = Path(__file__).parent / "native"

# channel order the library uses for mutes, usage counts and meters
CHANNELS = ["FM1", "FM2", "FM3", "FM4", "FM5", "FM6", "DAC", "PSG1", "PSG2", "PSG3", "Noise"]
CHANNEL_LABELS = [
    "FM 1", "FM 2", "FM 3", "FM 4", "FM 5", "FM 6", "DAC drums",
    "PSG square 1", "PSG square 2", "PSG square 3", "PSG noise",
]
ALL_CHANNELS_MASK = (1 << len(CHANNELS)) - 1
# model 1 consoles have a low pass on the output stage, this approximates it
MODEL1_LPF_HZ = 3400.0
# max playback speed warp used to pull small drift back in, 1% is about 17 cents
MAX_WARP = 0.01
# corrections bigger than this skip or hold right away, like MidiPlayer shifting its schedule
JUMP_WARP = 0.03

_lib = None
_lib_err: Optional[str] = None
_sd = None
_np = None


def _lib_names() -> List[str]:
    sysname = platform.system()
    if sysname == "Windows":
        return ["genesisband.dll"]
    if sysname == "Darwin":
        return ["libgenesisband.dylib"]
    return ["libgenesisband.so"]


def _load_lib():
    global _lib, _lib_err
    if _lib is not None:
        return _lib
    if _lib_err is not None:
        return None
    candidates = []
    env = os.environ.get("GENESISBAND_LIB")
    if env:
        candidates.append(Path(env))
    candidates += [NATIVE_DIR / n for n in _lib_names()]
    for path in candidates:
        if not path.exists():
            continue
        try:
            lib = ctypes.CDLL(str(path))
        except OSError as e:
            _lib_err = f"could not load {path.name}: {e}"
            logger.error(f"midi_band: {_lib_err}")
            return None
        vp, cp, dbl, i, u32, fl = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_double, ctypes.c_int, ctypes.c_uint32, ctypes.c_float
        lib.gb_version.restype = cp
        lib.gb_set_chip_type.argtypes = [i]
        lib.gb_vgm_open.restype = vp
        lib.gb_vgm_open.argtypes = [cp, ctypes.c_size_t, i, cp, i]
        lib.gb_vgm_info.restype = i
        lib.gb_vgm_info.argtypes = [vp, cp, i]
        lib.gb_vgm_set_loops.argtypes = [vp, i, dbl]
        lib.gb_midi_open.restype = vp
        lib.gb_midi_open.argtypes = [i, vp, vp, i, dbl, i]
        lib.gb_bank_names.restype = i
        lib.gb_bank_names.argtypes = [cp, i]
        lib.gb_close.argtypes = [vp]
        lib.gb_set_mute.argtypes = [vp, u32]
        lib.gb_set_lpf.argtypes = [vp, fl]
        lib.gb_set_gain.argtypes = [vp, fl]
        lib.gb_set_speed.argtypes = [vp, dbl]
        lib.gb_render.restype = i
        lib.gb_render.argtypes = [vp, vp, i]
        lib.gb_seek.argtypes = [vp, dbl]
        lib.gb_position.restype = dbl
        lib.gb_position.argtypes = [vp]
        lib.gb_length.restype = dbl
        lib.gb_length.argtypes = [vp]
        lib.gb_finished.restype = i
        lib.gb_finished.argtypes = [vp]
        lib.gb_levels.argtypes = [vp, vp]
        _lib = lib
        logger.info(f"midi_band: loaded {lib.gb_version().decode()} from {path}")
        return lib
    _lib_err = f"{_lib_names()[0]} not found in {NATIVE_DIR}"
    return None


def _load_audio() -> bool:
    global _sd, _np
    if _sd is not None:
        return True
    try:
        import numpy as np  # type: ignore
        import sounddevice as sd  # type: ignore
        _np, _sd = np, sd
        return True
    except Exception as e:
        logger.error(f"midi_band: genesis player needs sounddevice + numpy: {e}")
        return False


def native_available() -> bool:
    return _load_lib() is not None


def native_error() -> Optional[str]:
    _load_lib()
    return _lib_err


def _info_of(lib, h) -> dict:
    need = lib.gb_vgm_info(h, None, 0)
    buf = ctypes.create_string_buffer(need)
    lib.gb_vgm_info(h, buf, need)
    try:
        return json.loads(buf.value.decode("utf-8", "replace"))
    except Exception:
        return {}


def vgm_info(data: bytes) -> Optional[dict]:
    """GD3 tags, length, loop points and per channel usage of a vgm/vgz, None if unreadable."""
    lib = _load_lib()
    if lib is None or not data:
        return None
    err = ctypes.create_string_buffer(256)
    h = lib.gb_vgm_open(data, len(data), 48000, err, 256)
    if not h:
        logger.warning(f"midi_band: vgm open failed: {err.value.decode('utf-8', 'replace')}")
        return None
    try:
        info = _info_of(lib, h)
        length = lib.gb_length(h)
    finally:
        lib.gb_close(h)
    # default length as played with the stock 2 loops + fade
    info["length"] = max(0.0, float(length))
    return info


def bank_presets() -> list:
    """The built in FM bank as [{bank, program, name}], shaped like soundfont presets."""
    lib = _load_lib()
    if lib is None:
        return []
    need = lib.gb_bank_names(None, 0)
    buf = ctypes.create_string_buffer(need)
    lib.gb_bank_names(buf, need)
    out = []
    seen = set()
    for line in buf.value.decode("utf-8", "replace").splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        try:
            prog = int(parts[0])
        except ValueError:
            continue
        # several gm programs share one fm patch, list each patch once
        if parts[1] in seen:
            continue
        seen.add(parts[1])
        kind = parts[2] if len(parts) > 2 else "fm"
        out.append({"bank": 0, "program": prog, "name": parts[1] + (" (PSG)" if kind == "psg" else "")})
    return out


def channel_mask(indices) -> int:
    """Bitmask of channels to KEEP, from track indices into CHANNELS."""
    m = 0
    for i in indices or []:
        try:
            i = int(i)
        except (TypeError, ValueError):
            continue
        if 0 <= i < len(CHANNELS):
            m |= 1 << i
    return m


def _midi_bytes(msg) -> Optional[tuple]:
    t = getattr(msg, "type", "")
    if t not in ("note_on", "note_off", "control_change", "program_change", "pitchwheel", "aftertouch", "polytouch"):
        return None
    try:
        b = list(msg.bytes())
    except Exception:
        return None
    if not b or b[0] < 0x80 or b[0] >= 0xf0:
        return None
    b = (b + [0, 0])[:3]
    return b[0], b[1], b[2]


class GenesisPlayer:
    def __init__(self, gain: float = 0.5, device: Optional[str] = None):
        self.gain = max(0.0, min(2.0, float(gain)))
        self.device = device
        self.ym3438 = False
        self.lpf = 0.0
        self._lib = None
        self._h = None
        self._stream = None
        self._sr = 48000
        self._lock = threading.Lock()
        self._kind = ""            # "vgm" or "midi"
        self._playing = False
        self._paused = False
        self._started = False
        self._seeking = False
        self._scheduled_start = 0.0
        self._anchor = 0.0         # song time the playhead starts from at _scheduled_start
        self._paused_pos = 0.0
        self._warp = 0.0           # song seconds still to gain (+) or give back (-)
        self._speed = 1.0
        self._pos0 = 0.0           # song time of the first sample of the last block
        self._pos_t = 0.0          # monotonic time that sample reaches the speaker
        self._pos1 = 0.0
        self._duration = 0.0
        self._looping = False
        self._count_in_lead = 0.0
        self._current_song: Optional[str] = None
        self._current_tracks: List[str] = []
        self._mask = ALL_CHANNELS_MASK
        self._suppress_finish = False
        self._scratch = None
        self.on_finished = lambda: None

    # ----- availability -----

    def available(self) -> bool:
        return _load_audio() and _load_lib() is not None

    def unavailable_reason(self) -> str:
        if _load_lib() is None:
            return native_error() or "genesis library missing"
        if not _load_audio():
            return "sounddevice + numpy not installed"
        return ""

    def warmup(self) -> bool:
        return self.available()

    def list_presets(self) -> list:
        return bank_presets()

    def set_sound(self, ym3438: Optional[bool] = None, lpf: Optional[float] = None) -> None:
        if ym3438 is not None:
            self.ym3438 = bool(ym3438)
        if lpf is not None:
            self.lpf = max(0.0, float(lpf))

    # the keep warm tone always lives on the soundfont player
    def start_tone(self, level: float = 0.15) -> bool:
        return False

    def set_tone_gain(self, level: float) -> None:
        pass

    def stop_tone(self) -> None:
        pass

    # ----- device -----

    def _resolve_device(self):
        dev = self.device
        if dev is None or str(dev).strip() == "":
            return None
        try:
            return int(str(dev).strip())
        except (TypeError, ValueError):
            pass
        try:
            target = str(dev).strip().lower()
            for i, d in enumerate(_sd.query_devices()):
                if d.get("max_output_channels", 0) <= 0:
                    continue
                name = str(d.get("name", "")).lower()
                if target in name or name in target:
                    return i
        except Exception as e:
            logger.warning(f"midi_band: audio device match failed for '{dev}': {e}")
        return str(dev)

    def _device_rate(self) -> int:
        try:
            info = _sd.query_devices(self._resolve_device(), "output")
            sr = int(round(float(info.get("default_samplerate") or 48000)))
            return sr if 8000 <= sr <= 192000 else 48000
        except Exception:
            return 48000

    # ----- scheduling -----

    def _begin(self, h, kind: str, start_at_local: float, song: str, tracks: List[str],
               duration: float, looping: bool, count_in_lead: float = 0.0) -> bool:
        lib = self._lib
        lib.gb_set_gain(h, self.gain * 2.0)
        if self.lpf > 0:
            lib.gb_set_lpf(h, self.lpf)
        with self._lock:
            self._h = h
            self._kind = kind
            self._playing = True
            self._paused = False
            self._started = False
            self._seeking = False
            self._scheduled_start = float(start_at_local)
            self._anchor = 0.0
            self._paused_pos = 0.0
            self._warp = 0.0
            self._speed = 1.0
            self._pos0 = self._pos1 = 0.0
            self._pos_t = float(start_at_local)
            self._duration = float(duration)
            self._looping = bool(looping)
            self._count_in_lead = float(count_in_lead)
            self._current_song = song
            self._current_tracks = list(tracks)
        if not self._open_stream():
            self.stop_playback()
            return False
        logger.info(
            f"midi_band: scheduled genesis {kind} '{song}' in "
            f"{max(0.0, start_at_local - time.monotonic()):.2f}s, tracks={tracks}"
        )
        return True

    def schedule_vgm(self, data: bytes, start_at_local: float, song: str, tracks: List[str],
                     mask: int, loops: int = 2, fade: float = 8.0) -> bool:
        if not self.available():
            return False
        self.stop_playback()
        lib = self._lib = _load_lib()
        lib.gb_set_chip_type(1 if self.ym3438 else 0)
        self._sr = self._device_rate()
        err = ctypes.create_string_buffer(256)
        h = lib.gb_vgm_open(data, len(data), self._sr, err, 256)
        if not h:
            logger.error(f"midi_band: vgm open failed: {err.value.decode('utf-8', 'replace')}")
            return False
        lib.gb_vgm_set_loops(h, max(0, int(loops)), max(0.0, float(fade)))
        lib.gb_set_mute(h, ALL_CHANNELS_MASK & ~int(mask))
        self._mask = int(mask)
        length = lib.gb_length(h)
        return self._begin(h, "vgm", start_at_local, song, tracks,
                           max(0.0, length), length < 0)

    def schedule(self, events, start_at_local: float, song: str,
                 track_names: List[str], duration: float,
                 count_in_lead: float = 0.0) -> bool:
        """MidiPlayer compatible: [(offset_seconds, mido.Message)] on the FM bank."""
        if not self.available():
            return False
        self.stop_playback()
        lib = self._lib = _load_lib()
        lib.gb_set_chip_type(1 if self.ym3438 else 0)
        self._sr = self._device_rate()
        np = _np
        rows = []
        for off, msg in events:
            b = _midi_bytes(msg)
            if b is not None:
                rows.append((float(off), b))
        times = np.array([r[0] for r in rows], dtype=np.float64)
        msgs = np.array([r[1] for r in rows], dtype=np.uint8).reshape(-1)
        h = lib.gb_midi_open(self._sr, times.ctypes.data if len(rows) else None,
                             msgs.ctypes.data if len(rows) else None, len(rows),
                             float(duration), 0)
        if not h:
            return False
        self._mask = ALL_CHANNELS_MASK
        return self._begin(h, "midi", start_at_local, song, track_names, float(duration),
                           False, count_in_lead)

    def schedule_ticks(self, ticks, start_at_local: float, label: str = "soundcheck",
                       duration: float = 10.0) -> bool:
        try:
            import mido
        except Exception as e:
            logger.error(f"midi_band: mido missing for soundcheck: {e}")
            return False
        events = []
        for tk in ticks:
            try:
                offset, note, channel, velocity, length = tk
            except Exception:
                continue
            events.append((float(offset), mido.Message("note_on", channel=int(channel), note=int(note), velocity=int(velocity))))
            events.append((float(offset) + max(0.05, float(length)), mido.Message("note_off", channel=int(channel), note=int(note), velocity=0)))
        events.sort(key=lambda e: e[0])
        return self.schedule(events, start_at_local, label, [label], duration)

    # ----- audio thread -----

    def _open_stream(self) -> bool:
        try:
            self._stream = _sd.OutputStream(
                samplerate=self._sr,
                channels=2,
                dtype="float32",
                device=self._resolve_device(),
                latency="high",
                callback=self._callback,
                finished_callback=self._on_stream_finished,
            )
            self._stream.start()
            return True
        except Exception as e:
            logger.error(f"midi_band: genesis audio stream open failed: {e}")
            self._stream = None
            return False

    def _callback(self, outdata, frames, time_info, status):
        if status:
            logger.debug(f"midi_band: genesis stream status {status}")
        lib = self._lib
        with self._lock:
            h = self._h
            if h is None or not self._playing or self._paused or self._seeking:
                outdata.fill(0)
                return
            now = time.monotonic()
            # when this block actually reaches the speaker, so every member lines up at the dac
            lat = 0.0
            try:
                lat = float(time_info.outputBufferDacTime) - float(time_info.currentTime)
            except Exception:
                lat = 0.0
            if not (0.0 <= lat < 1.0):
                lat = 0.0
            dac_t = now + lat
            sr = self._sr
            k = 0
            if self._started and self._warp < -JUMP_WARP:
                # too far ahead to warp quietly, hold the chip for a moment instead
                self._anchor = lib.gb_position(h)
                self._scheduled_start = dac_t - self._warp
                self._started = False
                self._warp = 0.0
            elif self._started and self._warp > JUMP_WARP:
                # too far behind, run the chip forward without playing it, notes keep ringing
                self._skip(h, int(round(self._warp * sr)))
                self._warp = 0.0
            if not self._started:
                k = int(round((self._scheduled_start - dac_t) * sr))
                if k >= frames:
                    outdata.fill(0)
                    return
                if k < 0:
                    late = -k / float(sr)
                    if late > 0.25:
                        lib.gb_seek(h, self._anchor + late)
                    else:
                        self._skip(h, -k)
                    k = 0
                self._started = True
            if k > 0:
                outdata[:k] = 0
            n = frames - k
            block = n / float(sr)
            speed = 1.0
            if abs(self._warp) > 1e-4 and block > 0:
                rate = max(-MAX_WARP, min(MAX_WARP, self._warp / block))
                speed = 1.0 + rate
                self._warp -= rate * block
            if speed != self._speed:
                lib.gb_set_speed(h, speed)
                self._speed = speed
            self._pos0 = lib.gb_position(h)
            self._pos_t = dac_t + k / float(sr)
            alive = lib.gb_render(h, outdata[k:].ctypes.data, n) if n > 0 else 1
            self._pos1 = lib.gb_position(h)
            if not alive:
                self._playing = False
                raise _sd.CallbackStop

    def _skip(self, h, frames: int):
        if self._scratch is None:
            self._scratch = _np.zeros((4096, 2), dtype=_np.float32)
        while frames > 0:
            n = min(frames, len(self._scratch))
            self._lib.gb_render(h, self._scratch.ctypes.data, n)
            frames -= n

    def _on_stream_finished(self):
        if self._suppress_finish:
            return
        with self._lock:
            ended = not self._playing
        if not ended:
            return
        self._release(clear=True)
        try:
            self.on_finished()
        except Exception:
            pass

    def _close_stream(self, suppress: bool = True):
        st = self._stream
        self._stream = None
        if st is None:
            return
        self._suppress_finish = suppress
        try:
            st.stop()
        except Exception:
            pass
        try:
            st.close()
        except Exception:
            pass
        self._suppress_finish = False

    def _release(self, clear: bool):
        with self._lock:
            h = self._h
            self._h = None
            self._playing = False
            self._paused = False
            self._started = False
            if clear:
                self._current_song = None
                self._current_tracks = []
                self._duration = 0.0
                self._looping = False
                self._count_in_lead = 0.0
        if h is not None and self._lib is not None:
            self._lib.gb_close(h)

    # ----- transport -----

    def stop_playback(self):
        self._close_stream(suppress=True)
        self._release(clear=True)

    def _live_position(self) -> float:
        # caller holds the lock
        if self._paused:
            return self._paused_pos
        if not self._started:
            return self._anchor if self._playing else 0.0
        pos = self._pos0 + (time.monotonic() - self._pos_t) * self._speed
        return max(0.0, min(pos, self._pos1 + 0.05))

    def pause(self) -> bool:
        with self._lock:
            if not self._playing or self._paused:
                return False
            self._paused_pos = self._live_position()
            self._paused = True
            self._warp = 0.0
        return True

    def resume(self, start_at_local: float) -> bool:
        with self._lock:
            if not self._paused or self._h is None:
                return False
            # the chip carries on from where rendering stopped, keeps held notes ringing
            self._anchor = self._pos1 if self._started else self._paused_pos
            self._scheduled_start = float(start_at_local)
            self._started = False
            self._paused = False
            self._playing = True
            need_stream = self._stream is None
        if need_stream:
            self._open_stream()
        return True

    def seek_to(self, target_seconds: float, start_at_local: Optional[float] = None) -> bool:
        """Hard re-seek and restart from target at start_at_local, used for big drift."""
        lib = self._lib
        if self._h is None or lib is None:
            return False
        now = time.monotonic()
        if start_at_local is None:
            start_at_local = now
        # leave room for the seek itself so the start lands sample accurate
        start = max(float(start_at_local), now + 0.12)
        target = max(0.0, float(target_seconds) + (start - float(start_at_local)))
        with self._lock:
            self._seeking = True
            h = self._h
        try:
            lib.gb_set_speed(h, 1.0)
            lib.gb_seek(h, target)
        finally:
            with self._lock:
                self._speed = 1.0
                self._warp = 0.0
                self._anchor = target
                self._scheduled_start = start
                self._started = False
                self._paused = False
                self._playing = True
                self._seeking = False
                need_stream = self._stream is None
        if need_stream:
            self._open_stream()
        return True

    def nudge(self, delta_seconds: float) -> None:
        # same sign as MidiPlayer: positive delta moves the playhead back, negative catches up
        with self._lock:
            if not self._started:
                self._scheduled_start += float(delta_seconds)
            else:
                self._warp -= float(delta_seconds)

    def current_position(self) -> float:
        with self._lock:
            pos = self._live_position()
            if self._started and not self._paused:
                pos += self._warp
        if self._duration > 0 and not self._looping:
            pos = min(pos, self._duration)
        return max(0.0, pos)

    def is_playing(self) -> bool:
        return bool(self._playing and not self._paused and self._stream is not None)

    def set_gain(self, gain: float) -> float:
        g = max(0.0, min(2.0, float(gain)))
        self.gain = g
        with self._lock:
            h = self._h
        if h is not None and self._lib is not None:
            self._lib.gb_set_gain(h, g * 2.0)
        return g

    def mask(self) -> int:
        return self._mask

    def levels(self) -> List[float]:
        """Peak level per channel since the last call, CHANNELS order."""
        with self._lock:
            h = self._h
            if h is None or self._lib is None:
                return [0.0] * len(CHANNELS)
            buf = (ctypes.c_float * len(CHANNELS))()
            self._lib.gb_levels(h, buf)
        return [round(min(1.0, max(0.0, float(v))), 4) for v in buf]

    def status(self) -> dict:
        playing = self.is_playing()
        pos = self.current_position()
        lead = float(self._count_in_lead)
        in_count_in = playing and lead > 0 and pos < lead
        return {
            "playing": playing,
            "paused": self._paused,
            "song": self._current_song,
            "tracks": list(self._current_tracks),
            "position": max(0.0, pos - lead) if lead > 0 else pos,
            "duration": max(0.0, self._duration - lead) if lead > 0 else self._duration,
            "looping": self._looping,
            "gain": self.gain,
            "count_in_lead": lead,
            "count_in_remaining": max(0.0, lead - pos) if in_count_in else 0.0,
            "in_count_in": in_count_in,
            "has_soundfont": True,
            "engine": "genesis",
        }

    def shutdown(self):
        self.stop_playback()
