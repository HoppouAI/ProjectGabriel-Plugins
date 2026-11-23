<div align="center">

# Project Gabriel Plugins

**Drop in plugins for [Project Gabriel](https://github.com/HoppouAI/ProjectGabriel-Remastered),
the real time VRChat AI from [Hoppou.AI](https://hoppou.ai/).**

[![Host repo](https://img.shields.io/badge/host-ProjectGabriel--Remastered-1f6feb?style=for-the-badge&logo=github&logoColor=white)](https://github.com/HoppouAI/ProjectGabriel-Remastered)
[![Discord](https://img.shields.io/badge/discord-join-5865F2?style=for-the-badge&logo=discord&logoColor=white)](https://discord.gg/ZNWTYTk4Vq)
[![Website](https://img.shields.io/badge/site-hoppou.ai-ff66c4?style=for-the-badge)](https://hoppou.ai/)
[![License](https://img.shields.io/badge/license-AGPL--3.0-d22128?style=for-the-badge)](https://github.com/HoppouAI/ProjectGabriel-Remastered/blob/main/LICENSE)
[![Plugins](https://img.shields.io/badge/plugins-10-9333ea?style=for-the-badge)](#plugin-matrix)
[![API](https://img.shields.io/badge/api__version-2--4-2ea44f?style=for-the-badge)](#)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen?style=for-the-badge)](#contributing-a-plugin)

</div>

---

This repo is just plugins. Each top level folder is one self contained
plugin you can drop into your Gabriel install's `plugins/` folder and
it gets picked up on next startup. The host code itself lives in the
[ProjectGabriel-Remastered](https://github.com/HoppouAI/ProjectGabriel-Remastered)
repo. Want yours featured here? Open a PR.

> [!TIP]
> New here? Skim **[What is a plugin?](#what-is-a-plugin)** then jump
> to the **[plugin matrix](#plugin-matrix)** to see what's on offer.

---

## Table of contents

- [What is a plugin?](#what-is-a-plugin)
- [Plugin matrix](#plugin-matrix)
- [Plugins in detail](#plugins-in-detail)
  - [`diary/`](#diary--long-term-first-person-diary)
  - [`mood/`](#mood--persistent-emotion--intensity)
  - [`duo_song/`](#duo_song--lan-duet-two-halves-of-one-song)
  - [`midi_band/`](#midi_band--multi-instance-midi--audio-band)
  - [`pocket_tts/`](#pocket_tts--local-cpu-tts-via-kyutai-pocket-tts)
  - [`omnivoice_tts/`](#omnivoice_tts--gpu-tts-via-k2-fsa-omnivoice)
  - [`omnivoice_cpp_tts/`](#omnivoice_cpp_tts--native-gpu-tts-via-omnivoicecpp)
  - [`breeze_tts/`](#breeze_tts--bilingual-tts-via-breeze-tts-2cpp)
  - [`voiceid/`](#voiceid--voice-fingerprinting-and-recognition)
  - [`opencode_go/`](#opencode_go--run-the-local-backend-on-opencode-go)
  - [`example_hello/`](#example_hello--reference-plugin)
- [Installing plugins](#installing-plugins)
- [Updating, removing, disabling](#updating-removing-disabling)
- [Per tool toggles](#per-tool-toggles)
- [Trust mode](#trust-mode-for-plugins-that-need-the-host-api-key)
- [Contributing a plugin](#contributing-a-plugin)
- [License](#license)

---

## What is a plugin?

Plugins extend Gabriel without touching the core code. A plugin can:

| | Capability |
|---|---|
| **Tools** | Register Gemini function-calling tools the AI can use mid conversation |
| **TTS** | Add custom text to speech providers (picked with `provider` under `tts:` in `config\voice.yml`) |
| **STT / ASR** | Add custom speech to text providers for the local backend (`external_provider` under `local:` then `stt:` in `config\local.yml`, api v4) |
| **Vision** | Grab a screenshot of what the AI sees as JPEG bytes on demand, `ctx.capture_vision_frame()` (api v4) |
| **Chatbox** | Write to the VRChat chatbox (now playing displays, status banners) |
| **Prompt** | Inject extra text into the system prompt every session |
| **Events** | Hook lifecycle events (`startup`, `shutdown`, `message_in`, `message_out`) |
| **Audio** | Tap raw mic / TTS PCM via the `mic_chunk` / `tts_audio_chunk` events (api v3+) |
| **Discord** | Extend the optional Discord selfbot via `ctx.discord.*` (api v2+) |
| **State** | Persist their own data under `data/plugins/<name>/` |

Author guide for writing your own:
[plugins/README.md in the host repo](https://github.com/HoppouAI/ProjectGabriel-Remastered/blob/main/plugins/README.md).
Read that first.

---

## Plugin matrix

| Plugin | Type | What it does | Headline |
|---|---|---|---|
| [`diary/`](diary/) | Memory + Tools | A background sub-agent reads recent VRChat sessions every couple hours and writes first person diary entries (now with one screenshot of the scene per entry), keeps his latest days in the system prompt, and lets the AI read older days back. | `readDiary`, `searchDiary` |
| [`mood/`](mood/) | Prompt + Tool | Two-axis mood (emotion + 1-10 intensity) that survives restarts and is injected into every system prompt. | `setMood` |
| [`duo_song/`](duo_song/) | Tools + Audio | Two Gabriel instances on the same LAN sing duets in sync, one half per machine. | `startDuoSong` |
| [`midi_band/`](midi_band/) | Tools + Audio | A whole band of Gabriel instances plays a song together over LAN, either MIDI tracks via fluidsynth or uploaded audio stems, in sync. Standalone client included. | `startMidiBand` |
| [`pocket_tts/`](pocket_tts/) | TTS Provider | Local CPU TTS via Kyutai Pocket TTS. Streaming, ~6x realtime, persistent voice cloning from a clip. | `provider: pocket_tts` in `config\voice.yml` |
| [`omnivoice_tts/`](omnivoice_tts/) | TTS Provider | GPU TTS via k2-fsa OmniVoice. 600+ languages, voice cloning, voice design (`female, british accent`), sentence-batched streaming with optional CUDA graph cache. | `provider: omnivoice_tts` in `config\voice.yml` |
| [`omnivoice_cpp_tts/`](omnivoice_cpp_tts/) | TTS Provider | Same OmniVoice model on the native [omnivoice.cpp](https://github.com/ServeurpersoCom/omnivoice.cpp) engine via ctypes (no torch). Quantized GGUF, lower VRAM, faster (8x realtime on a 3060). On Windows the engine **and** weights auto-download on first run (prebuilt Vulkan, runs on any GPU). | `provider: omnivoice_cpp_tts` in `config\voice.yml` |
| [`breeze_tts/`](breeze_tts/) | TTS Provider | Bilingual English and Mandarin TTS via [Breeze-TTS-2.cpp](https://github.com/HoppouAI/Breeze-TTS-2.cpp). Runs as a separate server, so the sentence splitting happens server side and Gabriel's reply streams straight in. Voice cloning, voice design, real barge in, and free form vocal events like `(sigh)`. | `provider: breeze_tts` in `config\voice.yml` |
| [`voiceid/`](voiceid/) | Tools + Audio | Voice fingerprinting via AntSpeaker MECT. The AI can save a voice under a name and identify whoever is currently speaking. Model downloads on first run, old Resemblyzer voices migrate on their own. Weights are non-commercial (CC BY-NC-SA 4.0). | `saveVoice`, `identifyCurrentSpeaker` |
| [`opencode_go/`](opencode_go/) | Backend | Runs the local backend's brain on an [OpenCode](https://opencode.ai) Go or Zen subscription instead of a model on your own machine. Handles the routing session header the gateway demands, fixes up thinking fields and reasoning params per model, and lets the AI list and switch its own models. | `listOpenCodeModels`, `switchOpenCodeModel` |
| [`example_hello/`](example_hello/) | Reference | Minimal demo. Read this first when learning the plugin API. | `sayHello` |

---

## Plugins in detail

### [`diary/`](diary/) -- Long term first person diary

![version](https://img.shields.io/badge/version-1.3.0-9333ea) ![api](https://img.shields.io/badge/api-v4-2ea44f) ![enabled](https://img.shields.io/badge/default-enabled-2ea44f) ![deps](https://img.shields.io/badge/deps-none-grey)

A background sub-agent reads recent VRChat session transcripts every couple
of hours and writes a first person diary entry to a custom `.diary` file.
Gabriel gets tools to read his own diary back when he needs context the
structured memory system would not capture (vibes, ongoing jokes, how
people made him feel). His most recent entries are injected into the system
prompt every build so he actually remembers recent days without being told to
check, and one screenshot of what he's looking at gets grabbed at write time
and handed to the diarizer for visual color.

> [!IMPORTANT]
> Requires `save_conversations: true` under `privacy:` and `trusted: true`
> under `plugins:`, both in `config\gabriel.yml`, so the sub-agent can reuse
> the main Gemini key.
> See the [Trust mode](#trust-mode-for-plugins-that-need-the-host-api-key) section.

| | |
|---|---|
| **Model** | `gemini-3.1-flash-lite-preview` (configurable) |
| **Schedule** | every 2 hours, after a 5 minute warmup |
| **File** | `data/plugins/diary/gabriel.diary` (plain text, hand-editable) |
| **Vision** | one screenshot of the current view per entry, sent to the diarizer (api v4, optional) |
| **Tools** | `readDiary`, `searchDiary`, `listDiaryDates`, `updateDiaryNow` |

---

### [`mood/`](mood/) -- Persistent emotion + intensity

![version](https://img.shields.io/badge/version-1.1.0-9333ea) ![api](https://img.shields.io/badge/api-v2-2ea44f) ![enabled](https://img.shields.io/badge/default-enabled-2ea44f) ![deps](https://img.shields.io/badge/deps-none-grey)

Two dimensional mood system. Gabriel has an `emotion` (happy, sad, scared,
angry, amused, lonely, ...) and an `intensity` from 1 to 10. Both get
injected into the system prompt at every session start, and the AI can
change his own mood mid conversation by calling `setMood`. Mood persists
across restarts.

| | |
|---|---|
| **Built in emotions** | 21, overridable via `emotions.json` |
| **Intensity scale** | 1 to 10, overridable via `moods.json` |
| **File** | `data/plugins/mood/state.json` |
| **Tool** | `setMood` |

---

### [`duo_song/`](duo_song/) -- LAN duet, two halves of one song

![version](https://img.shields.io/badge/version-0.2.0-9333ea) ![api](https://img.shields.io/badge/api-v2-2ea44f) ![enabled](https://img.shields.io/badge/default-disabled-grey) ![deps](https://img.shields.io/badge/deps-pygame-blue)

Two Gabriel instances on the same local network sing a duet together. Each
duet song is a pair of audio files, one per singer: `SongName PT1.mp3` and
`SongName PT2.mp3` dropped into `sfx/music/duo/` on both machines. The host
plays PT1, the partner plays PT2, both trigger at the exact same moment via
a small TCP handshake plus a fast ping/pong clock sync (typical drift under
~30 ms on a quiet LAN).

| | |
|---|---|
| **Audio engine** | `pygame.mixer` (mp3 / ogg / wav / flac) |
| **Library path** | `sfx/music/duo/`, files named `<title> PT1.<ext>` / `<title> PT2.<ext>` |
| **Tools** | `startDuoSong`, `stopDuoSong`, `listDuoSongs`, `duoStatus` |
| **Requires** | `pygame>=2.5` |

---

### [`midi_band/`](midi_band/) -- Multi-instance MIDI + audio band

![version](https://img.shields.io/badge/version-0.21.0-9333ea) ![api](https://img.shields.io/badge/api-v1-2ea44f) ![enabled](https://img.shields.io/badge/default-disabled-grey) ![deps](https://img.shields.io/badge/deps-fluidsynth%20%2B%20sounddevice-blue) ![extras](https://img.shields.io/badge/extras-standalone%20client-ff66c4)

Turns a group of Gabriel instances on the same LAN into a live band. Two
modes: **MIDI band**, where the host loads a MIDI file and every bandmate
synths their assigned tracks via fluidsynth + a soundfont, and **audio
band**, where you upload up to 12 audio stems (vocals, bass, drums, etc)
of one song and bandmates play their assigned stems. Either way, on
`startMidiBand` everyone plays at the exact same moment. A standalone
client ships in the same folder so non-Gabriel users can join the band
too.

| | |
|---|---|
| **Synthesis** | `pyfluidsynth` + a `.sf2` soundfont (midi mode), `sounddevice` (audio mode) |
| **Library path** | `sfx/midi/` on the host, clients receive files on demand |
| **Tools** | `listMidiSongs`, `loadMidiSong`, `listBandMembers`, `autoAssignBandTracks`, `assignBandTracks`, `startMidiBand`, `stopMidiBand`, `bandStatus` |
| **Standalone client** | [`midi_band/standalone/`](midi_band/standalone/) (uv / pip) |
| **Requires** | `mido>=1.3`, `pyfluidsynth>=1.3`, `sounddevice>=0.4`, `soundfile>=0.12`, `numpy>=1.23` |

---

### [`pocket_tts/`](pocket_tts/) -- Local CPU TTS via Kyutai Pocket TTS

![version](https://img.shields.io/badge/version-0.1.1-9333ea) ![api](https://img.shields.io/badge/api-v2-2ea44f) ![enabled](https://img.shields.io/badge/default-enabled-2ea44f) ![cpu](https://img.shields.io/badge/CPU-only-blue) ![cloning](https://img.shields.io/badge/voice%20cloning-yes-ff66c4)

Drop in TTS provider backed by [kyutai-labs/pocket-tts](https://github.com/kyutai-labs/pocket-tts).
Runs entirely on the CPU, no GPU, no api keys, no separate server. Streams
audio chunk by chunk through the same sentence pipeline the built in
providers use. Supports the full pretrained voice catalog plus persistent
voice cloning from any clean ~10 to 30 second audio clip, with the
extracted voice state cached to `.safetensors` so restarts are instant.

| | |
|---|---|
| **Provider id** | `pocket_tts` (set `provider: pocket_tts` under `tts:` in `config\voice.yml`) |
| **Languages** | English (distilled, default), French, German, Italian, Spanish, Portuguese (24L variants) |
| **Output** | 16-bit PCM mono 24 kHz, ~200 ms first chunk, ~6x realtime on M4 |
| **Cache** | `data/plugins/pocket_tts/voices/<name>_<hash>.safetensors` |
| **Requires** | `pocket-tts>=2.1`, `torch>=2.5`, `stream2sentence`, `nltk`, `safetensors` |

---

### [`omnivoice_tts/`](omnivoice_tts/) -- GPU TTS via k2-fsa OmniVoice

![version](https://img.shields.io/badge/version-0.1.0-9333ea) ![api](https://img.shields.io/badge/api-v2-2ea44f) ![enabled](https://img.shields.io/badge/default-enabled-2ea44f) ![gpu](https://img.shields.io/badge/GPU-required-red) ![cloning](https://img.shields.io/badge/voice%20cloning-yes-ff66c4) ![design](https://img.shields.io/badge/voice%20design-yes-blueviolet) ![languages](https://img.shields.io/badge/languages-600%2B-yellow)

GPU TTS provider backed by [k2-fsa/OmniVoice](https://github.com/k2-fsa/OmniVoice),
a 0.6B parameter diffusion language model. State of the art voice cloning
quality, plus a unique voice design mode where you describe a voice with
attributes (`female, low pitch, british accent`) without any reference
audio. 600+ language support out of one model. The plugin streams
sentence by sentence with batched generation to saturate the GPU, plus
an anchor sentence trick so auto-voice mode stays consistent across a
full reply. Background warmup at plugin load, optional FA2 + shape-keyed
CUDA graph cache on the LLM forward, voice clone prompts cached to disk.

| | |
|---|---|
| **Provider id** | `omnivoice_tts` (set `provider: omnivoice_tts` under `tts:` in `config\voice.yml`) |
| **Model** | `k2-fsa/OmniVoice` (0.6B diffusion LM, ~1.5 GB weights from HF) |
| **Modes** | Voice cloning (`ref_audio`), voice design (`instruct`), or auto with anchor sentence |
| **Output** | 16-bit PCM mono, native 24 kHz, resampled to host `audio.receive_sample_rate` if different |
| **Cache** | `data/plugins/omnivoice_tts/voices/<stem>_<hash>.pt` |
| **Perf** | Opt-in CUDA graph cache (~1.6x on LLM), opt-in flash-attn 2, low-vram auto-detect under 8.5 GB |
| **Requires** | `omnivoice>=0.1.5`, `torch>=2.5`, `torchaudio`, `stream2sentence`, `nltk`, `scipy` |

---

### [`omnivoice_cpp_tts/`](omnivoice_cpp_tts/) -- Native GPU TTS via omnivoice.cpp

![version](https://img.shields.io/badge/version-0.2.2-9333ea) ![api](https://img.shields.io/badge/api-v2-2ea44f) ![enabled](https://img.shields.io/badge/default-enabled-2ea44f) ![engine](https://img.shields.io/badge/engine-omnivoice.cpp-orange) ![no torch](https://img.shields.io/badge/no-torch-2ea44f) ![cloning](https://img.shields.io/badge/voice%20cloning-yes-ff66c4) ![design](https://img.shields.io/badge/voice%20design-yes-blueviolet)

The fast sibling of `omnivoice_tts`. Same k2-fsa OmniVoice model, but the
synthesis runs in the native [omnivoice.cpp](https://github.com/ServeurpersoCom/omnivoice.cpp)
library (C++/GGML) pulled in-process through ctypes. No torch, no diffusion
stack, no server. Loads quantized GGUF weights (Q4_K_M by default), so it is
lighter on VRAM and noticeably faster than the python plugin. Streams
sentence by sentence through the same pipeline, supports voice design and
voice cloning, and normalizes OmniVoice's nonverbal tags
(`[laughter]`, `[sigh]`, ...). On Windows both the engine and the GGUF
weights auto-download on first run (a prebuilt Vulkan build that runs on any
GPU), so it just works. On Linux/macOS, or for a faster CUDA build, build
the native lib yourself and point `lib_dir` at it. See the
[plugin README](omnivoice_cpp_tts/) for the build guide.

| | |
|---|---|
| **Provider id** | `omnivoice_cpp_tts` (set `provider: omnivoice_cpp_tts` under `tts:` in `config\voice.yml`) |
| **Engine** | [omnivoice.cpp](https://github.com/ServeurpersoCom/omnivoice.cpp) via ctypes, C ABI `OV_ABI_VERSION 2` |
| **Model** | [Serveurperso/OmniVoice-GGUF](https://huggingface.co/Serveurperso/OmniVoice-GGUF), base + tokenizer GGUF, auto-downloaded |
| **Variants** | `Q4_K_M` (default, low VRAM), `Q8_0`, `BF16`, `F32` |
| **Modes** | Voice cloning (`ref_audio` + `ref_text`, no ASR), voice design (`instruct`), or auto |
| **Output** | 16-bit PCM mono, native 24 kHz, resampled to host rate if different |
| **Native lib** | auto-downloads on Windows (prebuilt Vulkan, any GPU). Override with `lib_dir` / `OMNIVOICE_CPP_DIR` for your own CUDA or non-Windows build |
| **Requires** | `numpy`, `stream2sentence`, `nltk`, `huggingface_hub`, `soundfile` (no torch) |

---

### [`breeze_tts/`](breeze_tts/) -- Bilingual TTS via Breeze-TTS-2.cpp

![version](https://img.shields.io/badge/version-0.1.0-9333ea) ![api](https://img.shields.io/badge/api-v2-2ea44f) ![enabled](https://img.shields.io/badge/default-enabled-2ea44f) ![engine](https://img.shields.io/badge/engine-breeze--tts--2.cpp-orange) ![cloning](https://img.shields.io/badge/voice%20cloning-yes-ff66c4) ![design](https://img.shields.io/badge/voice%20design-yes-blueviolet) ![barge in](https://img.shields.io/badge/barge%20in-yes-2ea44f)

Breeze TTS 2 running on [Breeze-TTS-2.cpp](https://github.com/HoppouAI/Breeze-TTS-2.cpp),
a C++/GGUF implementation of [Breeze TTS 2](https://huggingface.co/BreezeBlue/Breeze-TTS-2).
English and Mandarin, 24 kHz, about 1.2x realtime at Q8_0 on a 3060.

The model sits in a separate `breeze-server` process and the plugin talks to
it over that server's websocket API, so nothing heavy loads inside Gabriel.
That server buffers text and drains it on sentence boundaries itself, which
means this is the one TTS plugin with no local sentence splitter: Gabriel's
reply is forwarded verbatim as it streams. Interrupting is the server's own
`cancel`, so barge in stops part way through a sentence rather than after it.
One socket is held for the whole run, so the reference clip is encoded once
and every turn after the first starts in about half a second. Start the
server yourself or let the plugin launch it with `auto_start`.

| | |
|---|---|
| **Provider id** | `breeze_tts` (set `provider: breeze_tts` under `tts:` in `config\voice.yml`) |
| **Engine** | [Breeze-TTS-2.cpp](https://github.com/HoppouAI/Breeze-TTS-2.cpp) server over its websocket API |
| **Model** | [HoppouAI/Breeze-TTS-2.cpp](https://huggingface.co/HoppouAI/Breeze-TTS-2.cpp), `q8_0` recommended |
| **Modes** | Saved `voice_id`, cloning (`ref_audio` + `ref_text`), or voice design (`instruction`) |
| **Vocal events** | `[laughs]` becomes `(laugh)` when `vocal_events` is on. Free form vocabulary, needs `cfg_scale` 2 to 3 |
| **Output** | 16-bit PCM mono, native 24 kHz, resampled to host rate if different |
| **Server** | run it yourself, or set `auto_start` with `exe` and `model` |
| **Requires** | `websockets`, `numpy`, `requests` (all already host deps) |

---

### [`voiceid/`](voiceid/) -- Voice fingerprinting and recognition

![version](https://img.shields.io/badge/version-0.4.0-9333ea) ![api](https://img.shields.io/badge/api-v3-2ea44f) ![enabled](https://img.shields.io/badge/default-enabled-2ea44f) ![encoder](https://img.shields.io/badge/encoder-AntSpeaker%20MECT-ff66c4) ![license](https://img.shields.io/badge/weights-CC%20BY--NC--SA%204.0-orange)

Voice fingerprinting for Gabriel. It keeps a few seconds of recent mic audio and, when Gabriel asks,
fingerprints the newest thing someone said with [AntSpeaker](https://github.com/ant-research/AntSpeaker)
MECT and matches it against the voices he has saved. Clips that sound like two people are refused instead
of being saved under one name.

The model downloads on first run (about 46 MB, pinned and checksum verified). Old Resemblyzer voices move
over to the new model on their own as people talk, and short clips are kept per person so a future model
change can re-fingerprint everyone without saving them again.

> **Non-commercial:** the AntSpeaker weights are CC BY-NC-SA 4.0, so this plugin is for personal use. See
> the [plugin readme](voiceid/README.md#license) for the full license breakdown.

| | |
|---|---|
| **Encoder** | AntSpeaker MECT-B2 (VoxCeleb2 + VoxBlink2), 9.6M params, about 80 ms per check on a GPU |
| **Storage** | `data/plugins/voiceid/` fingerprints plus a few short clips per person (no pickle) |
| **Tools** | `saveVoice`, `identifyCurrentSpeaker`, `listSavedVoices`, `forgetVoice`, `renameVoice` |
| **Requires** | `torch`, `numpy`, host with api v3+ (`resemblyzer` only while old voices are still moving over) |

---

### [`opencode_go/`](opencode_go/) -- Run the local backend on OpenCode Go

![version](https://img.shields.io/badge/version-0.1.0-9333ea) ![api](https://img.shields.io/badge/api-v4-2ea44f) ![enabled](https://img.shields.io/badge/default-enabled-2ea44f) ![backend](https://img.shields.io/badge/backend-local-orange) ![deps](https://img.shields.io/badge/deps-none-grey)

Points Gabriel's local backend brain at an [OpenCode](https://opencode.ai) Go
or Zen subscription, so the thinking happens on their servers instead of a model
on your own machine. 37 models on a Go key, 28 of them reachable over the plain
chat protocol the local backend speaks.

The local backend speaks plain OpenAI chat completions, but the gateway has
rules a plain HTTP client walks straight into. Since 2026/09/05 it answers
`400 MissingSessionID` to any request without an `x-opencode-session` header,
because it wants a stable id per conversation to pin one conversation to one
backend and keep the prompt cache warm. Beyond that, seven models stream their
thinking under a field name the host never reads, eight are thinking-only and
reject being switched off, one refuses `temperature` outright, and the config
key `reasoning_effort: off` is not a value the gateway knows (`none` is). The
DeepSeek models also want their thinking text replayed on every assistant turn.

The plugin handles all of it inside the client the local backend builds. No
proxy, no second process. It also gives Gabriel two tools so he can see what
his key can actually run and switch his own brain mid session.

```
backend: local

local:
  llm:
    base_url: "https://opencode.ai/inference/go/openai/v1"
    model: "deepseek-v4.1-flash"
    api_key: "<your OpenCode API key>"
```

| | |
|---|---|
| **Applies to** | `backend: local` only, and only when the local server is an `opencode.ai` URL |
| **Works with** | OpenCode Go, OpenCode Go Plus, and pay-as-you-go Zen |
| **Models** | 28 usable on a Go key, 2 of them free. The other 9 reply over protocols this plugin does not speak, and it says which and why |
| **Fixes** | routing session header, thinking field names, `reasoning_effort` values, thinking-only models, DeepSeek thinking replay, gateway error messages |
| **Tools** | `listOpenCodeModels`, `switchOpenCodeModel` |
| **Requires** | nothing to install, `httpx` ships with the host |

---

### [`example_hello/`](example_hello/) -- Reference plugin

![version](https://img.shields.io/badge/version-1.1.0-9333ea) ![api](https://img.shields.io/badge/api-v2-2ea44f) ![enabled](https://img.shields.io/badge/default-disabled-grey) ![deps](https://img.shields.io/badge/deps-none-grey)

Minimal demo. Registers a `sayHello` tool and hooks `startup` / `shutdown`
events. Disabled by default, flip `enabled: true` in its `plugin.yml` to
see it in action. **Read this one first if you're learning the API.**

---

## Installing plugins

Plugins live in the `plugins/` folder of your Gabriel install (the
`ProjectGabriel-Remastered` repo, NOT this one). Easiest workflow is to
clone this repo right next to your Gabriel install so the paths stay
short:

```
your-projects/
  ProjectGabriel-Remastered/   <- your gabriel install
  ProjectGabriel-Plugins/      <- this repo, cloned next to it
```

Then from a PowerShell terminal inside `ProjectGabriel-Remastered/`:

<details>
<summary><b>1. Copy the plugin folder you want into <code>plugins/</code></b></summary>

One liner, swap `diary` for whatever plugin you want:

```powershell
Copy-Item -Recurse -Force ..\ProjectGabriel-Plugins\diary plugins\
```

To install all of them in one go:

```powershell
Get-ChildItem ..\ProjectGabriel-Plugins -Directory |
  Where-Object { Test-Path "$($_.FullName)\plugin.yml" } |
  ForEach-Object { Copy-Item -Recurse -Force $_.FullName plugins\ }
```

</details>

<details>
<summary><b>2. Make sure it's enabled</b></summary>

Open `plugins\<name>\plugin.yml` and confirm `enabled: true`. Most ship
that way already, except `duo_song`, `midi_band`, and `example_hello`
which default to off.

</details>

<details>
<summary><b>3. Install python deps (if any)</b></summary>

Gabriel ships `uv` in `bin\` so you don't need a system pip:

```powershell
# one package
.\bin\uv.exe pip install resemblyzer

# everything for a specific plugin in one shot
.\bin\uv.exe pip install (Get-Content plugins\voiceid\plugin.yml |
    Select-String '^\s*-\s' | ForEach-Object { ($_ -split '-\s+')[1].Trim() })
```

The host warns about missing deps on startup but never auto-installs.
A lot of plugins ship with no extra deps.

</details>

<details>
<summary><b>4. Optional config</b></summary>

Each plugin's own README lists its knobs. Open `config\gabriel.yml` in
Gabriel, find the `plugins:` section (add it if it is not there) and put a
block named after the plugin under it. Any api keys or passwords a plugin
needs go in `config\secrets.yml` instead, under the same `plugins:` and
plugin name, so they stay out of the files you share. Some plugins also
support a sidecar `config.yml` inside their own folder
(`plugins\<name>\config.yml`), which wins over the main config for that
plugin.

```yaml
# config\gabriel.yml
plugins:
  diary:
    interval_hours: 2
```

Plugins that need raw access to the host's gemini key (like `diary`) also
need `trusted: true` under `plugins:` in `config\gabriel.yml`. See [Trust mode](#trust-mode-for-plugins-that-need-the-host-api-key).

</details>

<details>
<summary><b>5. Restart Gabriel</b></summary>

You should see something like:

```
[plugins] loaded plugin 'diary' v1.3.0
```

in the log. If the plugin registers tools, they show up in
`config\tools.yml` under `plugin_tools.<name>` set to `true` after the
first run.

</details>

---

## Updating, removing, disabling

**Update** by re-copying from this repo. Run `git pull` here, then re-run
the copy command above. Your plugin settings in `config\gabriel.yml` and
`config\secrets.yml` stay put.

**Remove** a plugin: delete its folder under `plugins\` and restart.

**Disable** without deleting: flip `enabled: false` in its `plugin.yml`.

---

## Per tool toggles

After first run, every plugin tool ends up listed in `config/tools.yml`
under `plugin_tools.<plugin>.<tool_name>`. Flip any of those to `false`
to hide a single tool from the model without disabling the whole plugin.

```yaml
plugin_tools:
  diary:
    readDiary: true
    searchDiary: true
    listDiaryDates: false   # the model won't see this one anymore
    updateDiaryNow: true
```

---

## Trust mode (for plugins that need the host api key)

Gabriel sandboxes `ctx.config` by default. Plugins can read their own
settings (their block under `plugins:`) via `ctx.plugin_config()` but reads of
sensitive things like `ctx.config.api_key`, mongo strings, vrchat password
or discord token raise `PermissionError`.

A handful of plugins here (notably `diary/`) reuse the main gemini key
for a background sub-agent. To enable those, set this in `config\gabriel.yml`:

```yaml
plugins:
  enabled: true
  trusted: true
```

Default is `false`. Only flip this on if you trust every plugin in your
`plugins/` folder, the toggle is global. Plugins should mention in their
own README if they need it.

---

## Contributing a plugin

PRs welcome. Rough rules:

| Rule | |
|---|---|
| Layout | One folder per plugin at the repo root, folder name matches `name:` in `plugin.yml`. |
| Manifest | `plugin.yml` with `name`, `version`, `api_version`, `author`, `description`, `enabled`. |
| Docs | Short `README.md` in the plugin folder explaining what it does, what config it reads, any external services it depends on. |
| Deps | List pip deps in `plugin.yml :: requirements:`. Don't bundle wheels or binaries. |
| Privacy | No bundled secrets, api keys, or personal data. `data/` style runtime state is the host's responsibility. |
| License | AGPL-3.0 compatible (matches the host project). |
| Honesty | If your plugin needs a private or external service, say so up front in the README. |

Reference plugins in order of complexity:

1. [`example_hello/`](example_hello/) -- bare minimum, one tool, two event subs.
2. [`mood/`](mood/) -- persistent state, prompt contributor, JSON overrides.
3. [`pocket_tts/`](pocket_tts/) -- CPU TTS provider with streaming + voice cloning + sidecar config + background warmup.
4. [`omnivoice_tts/`](omnivoice_tts/) -- GPU TTS provider with sentence-batched streaming, voice cloning, voice design, anchor sentence trick, opt-in CUDA graph cache.
5. [`diary/`](diary/) -- background scheduler, sub-agent calling another Gemini model, structured output, multiple tools.

Read those before asking how to do anything. Most patterns are already
demonstrated there.

The full author guide and all `PluginContext` surface details live in the
host repo at
[plugins/README.md](https://github.com/HoppouAI/ProjectGabriel-Remastered/blob/main/plugins/README.md).

---

## License

Same license as the host project: GNU Affero General Public License v3.0.
See [LICENSE](https://github.com/HoppouAI/ProjectGabriel-Remastered/blob/main/LICENSE)
in the host repo for details.

Some plugins pull in third party models with their own terms, noted in that plugin's readme. The
`voiceid` model weights in particular are CC BY-NC-SA 4.0 (non-commercial).

<div align="center">

---

Made with care for [Project Gabriel](https://github.com/HoppouAI/ProjectGabriel-Remastered)
&middot;
[Hoppou.AI](https://hoppou.ai/)
&middot;
[Discord](https://discord.gg/ZNWTYTk4Vq)

</div>
