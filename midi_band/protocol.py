"""Shared protocol constants for midi_band plugin and standalone client."""
from __future__ import annotations

import json

DEFAULT_PORT = 8784
PROTO_VERSION = 1
# midi files travel over a single newline JSON line as base64. bump the
# stream reader limit so multi-MB songs dont get truncated.
READER_LIMIT = 16 * 1024 * 1024

# message types
HELLO = "hello"
WELCOME = "welcome"
PING = "ping"
PONG = "pong"
PREPARE = "prepare"
READY = "ready"
NACK = "nack"
PLAY = "play"
STOP = "stop"
PAUSE = "pause"
RESUME = "resume"
VOLUME = "volume"
SYNC_TICK = "sync_tick"
ASSIGNMENTS = "assignments"
SOUNDCHECK = "soundcheck"
TONE = "tone"
ERROR = "error"

# band modes. carried on PREPARE so the client knows whether it's getting a
# midi file + track indices or a set of audio stems to fetch over http.
MODE_MIDI = "midi"
MODE_AUDIO = "audio"
# vgm rips played on the emulated genesis chips, tracks are chip channels
MODE_VGM = "vgm"
MODES = (MODE_MIDI, MODE_AUDIO, MODE_VGM)

# what synthesizes midi band mode, band wide
ENGINE_SOUNDFONT = "soundfont"
ENGINE_GENESIS = "genesis"


def encode(msg: dict) -> bytes:
    return (json.dumps(msg) + "\n").encode("utf-8")


def decode(line: bytes) -> dict:
    return json.loads(line.decode("utf-8"))
