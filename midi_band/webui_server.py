"""Tiny stdlib HTTP server for the midi_band library.

Serves static UI files and a small JSON control API: list/upload/delete
songs and control playback (load, play, stop, pause, resume, volume,
soundcheck, auto-assign). Runs in a background thread so it doesn't
block the asyncio band server. No extra deps.
"""
from __future__ import annotations

import asyncio
import json
import logging
import queue
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional, Any
from urllib.parse import unquote, urlparse, parse_qs

logger = logging.getLogger(__name__)

# the built Vite app lives here. webui/ holds the source project, the host
# only ever serves the compiled output under webui/dist/.
WEBUI_DIR = Path(__file__).parent / "webui" / "dist"
ALLOWED_EXT = {".mid", ".midi"}
MAX_UPLOAD = 32 * 1024 * 1024  # 32 MiB cap per request
# audio stems are way bigger than midis, a single uncompressed wav can run
# into the tens of MB, so the per-file audio cap is much roomier.
AUDIO_MAX_UPLOAD = 256 * 1024 * 1024
# plain vgm rips with lots of dac samples can run to a few tens of MB
VGM_MAX_UPLOAD = 64 * 1024 * 1024

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".map": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".txt": "text/plain; charset=utf-8",
    ".wav": "audio/wav",
    ".flac": "audio/flac",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
}


def _safe_name(name: str) -> Optional[str]:
    # strip path bits, keep base filename only
    name = name.replace("\\", "/").split("/")[-1].strip()
    if not name or name in (".", ".."):
        return None
    # block control chars and weird stuff
    if re.search(r"[\x00-\x1f<>:\"|?*]", name):
        return None
    if Path(name).suffix.lower() not in ALLOWED_EXT:
        return None
    return name


class _Handler(BaseHTTPRequestHandler):
    server_version = "midi_band-webui/1.0"

    # silence the default per-request stderr spam, route to logger instead
    def log_message(self, fmt, *args):
        logger.debug("midi_band webui: " + fmt, *args)

    def _json(self, code: int, body: dict):
        data = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _serve_static(self, url_path: str):
        # map a url path to a file under dist/. unknown non-asset paths fall
        # back to index.html so client-side routing works. path traversal
        # outside dist/ is blocked.
        if not WEBUI_DIR.exists():
            return self.send_error(
                503, "webui not built: run 'npm install && npm run build' in midi_band/webui"
            )
        rel = unquote(url_path).lstrip("/") or "index.html"
        try:
            target = (WEBUI_DIR / rel).resolve()
            target.relative_to(WEBUI_DIR.resolve())
        except (ValueError, OSError):
            return self.send_error(403)
        if not target.is_file():
            target = (WEBUI_DIR / "index.html").resolve()
            if not target.is_file():
                return self.send_error(404)
        try:
            data = target.read_bytes()
        except Exception:
            return self.send_error(404)
        ct = CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream")
        # hashed assets are content-addressed so they can cache forever,
        # everything else (mainly index.html) must always revalidate.
        if target.parent.name == "assets":
            cache = "public, max-age=31536000, immutable"
        else:
            cache = "no-cache"
        self.send_response(200)
        self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/songs":
            return self._handle_list()
        if path == "/api/status":
            return self._handle_status()
        if path == "/api/sync":
            return self._handle_sync()
        if path == "/api/presets":
            return self._handle_presets_list()
        if path == "/api/soundfont":
            return self._handle_soundfont()
        if path == "/api/mode":
            return self._handle_mode_get()
        if path == "/api/audio_songs":
            return self._handle_audio_list()
        if path == "/api/stem":
            return self._handle_stem()
        if path == "/api/vgm_songs":
            return self._handle_vgm_list()
        if path == "/api/genesis":
            return self._handle_genesis_get()
        if path == "/api/levels":
            return self._handle_levels()
        if path.startswith("/api/"):
            return self.send_error(404)
        return self._serve_static(path)

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/upload":
            return self._handle_upload()
        if path == "/api/load":
            return self._handle_load()
        if path == "/api/auto_assign":
            return self._call_async("auto_assign_sync")
        if path == "/api/assign":
            return self._handle_assign()
        if path == "/api/songs/rename":
            return self._handle_song_rename()
        if path == "/api/parse_mode":
            return self._handle_parse_mode()
        if path == "/api/presets/save":
            return self._handle_preset_save()
        if path == "/api/presets/load":
            return self._handle_preset_load()
        if path == "/api/presets/rename":
            return self._handle_preset_rename()
        if path == "/api/presets/delete":
            return self._handle_preset_delete()
        if path == "/api/play":
            return self._call_async("start_playback")
        if path == "/api/stop":
            return self._call_async("stop_playback")
        if path == "/api/pause":
            return self._call_async("pause_playback")
        if path == "/api/resume":
            return self._call_async("resume_playback")
        if path == "/api/volume":
            return self._handle_volume()
        if path == "/api/track_instrument":
            return self._handle_track_instrument()
        if path == "/api/conductor/stream":
            return self._handle_conductor_stream()
        if path == "/api/conductor/reset":
            return self._handle_conductor_reset()
        if path == "/api/soundcheck":
            return self._handle_soundcheck()
        if path == "/api/tone":
            return self._handle_tone()
        if path == "/api/mode":
            return self._handle_mode_set()
        if path == "/api/load_audio":
            return self._handle_load_audio()
        if path == "/api/audio_songs/create":
            return self._handle_audio_create()
        if path == "/api/audio_songs/upload":
            return self._handle_audio_upload()
        if path == "/api/audio_songs/rename_stem":
            return self._handle_audio_rename_stem()
        if path == "/api/audio_songs/delete_stem":
            return self._handle_audio_delete_stem()
        if path == "/api/vgm_upload":
            return self._handle_vgm_upload()
        if path == "/api/load_vgm":
            return self._handle_load_vgm()
        if path == "/api/genesis":
            return self._handle_genesis_set()
        self.send_error(404)

    def do_DELETE(self):
        path = self.path.split("?", 1)[0]
        m = re.match(r"^/api/audio_songs/(.+)$", path)
        if m:
            return self._handle_audio_delete_song(unquote(m.group(1)))
        m = re.match(r"^/api/vgm_songs/(.+)$", path)
        if m:
            return self._handle_vgm_delete(unquote(m.group(1)))
        m = re.match(r"^/api/songs/(.+)$", path)
        if m:
            return self._handle_delete(unquote(m.group(1)))
        self.send_error(404)

    def _handle_list(self):
        store = getattr(self.server, "_store", None)
        if store is None:
            return self._json(500, {"result": "error", "message": "no library"})
        srv = getattr(store, "band_server", None)

        def display_for(name: str) -> str:
            if srv is not None:
                try:
                    return srv.song_display_name(name)
                except Exception:
                    pass
            for ext in (".midi", ".mid"):
                if name.lower().endswith(ext):
                    return name[: -len(ext)]
            return name

        try:
            entries = []
            for p in sorted(store.library_dir.glob("*.mid")):
                try:
                    entries.append({"name": p.name, "size": p.stat().st_size,
                                    "display": display_for(p.name)})
                except Exception:
                    continue
            for p in sorted(store.library_dir.glob("*.midi")):
                try:
                    entries.append({"name": p.name, "size": p.stat().st_size,
                                    "display": display_for(p.name)})
                except Exception:
                    continue
            return self._json(200, {
                "result": "ok",
                "instance": store.instance_name,
                "library": str(store.library_dir),
                "songs": entries,
            })
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_upload(self):
        store = getattr(self.server, "_store", None)
        if store is None:
            return self._json(500, {"result": "error", "message": "no library"})
        ctype = self.headers.get("Content-Type", "")
        m = re.search(r"boundary=([^\s;]+)", ctype)
        if not m:
            return self._json(400, {"result": "error", "message": "no multipart boundary"})
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except Exception:
            length = 0
        if length <= 0 or length > MAX_UPLOAD:
            return self._json(413, {"result": "error", "message": "upload too large or empty"})
        body = self.rfile.read(length)
        boundary = ("--" + m.group(1)).encode("utf-8")
        # split by boundary, drop empty first chunk and trailing -- chunk
        parts = body.split(boundary)
        saved_name = None
        saved_size = 0
        for part in parts:
            part = part.strip(b"\r\n")
            if not part or part == b"--":
                continue
            try:
                head, _, content = part.partition(b"\r\n\r\n")
            except Exception:
                continue
            headers = head.decode("utf-8", "replace")
            disp_match = re.search(
                r'filename="([^"]+)"', headers, re.IGNORECASE
            )
            if not disp_match:
                continue
            raw_name = disp_match.group(1)
            name = _safe_name(raw_name)
            if not name:
                return self._json(400, {
                    "result": "error",
                    "message": f"rejected filename: {raw_name!r}",
                })
            # trim trailing CRLF that always sits before the next boundary
            data = content[:-2] if content.endswith(b"\r\n") else content
            try:
                store.library_dir.mkdir(parents=True, exist_ok=True)
                target = store.library_dir / name
                target.write_bytes(data)
                saved_name = name
                saved_size = len(data)
                logger.info(f"midi_band webui: saved {name} ({saved_size} bytes)")
            except Exception as e:
                return self._json(500, {"result": "error", "message": str(e)})
            break  # one file per request, frontend posts them one-by-one
        if not saved_name:
            return self._json(400, {"result": "error", "message": "no file in request"})
        return self._json(200, {
            "result": "ok", "name": saved_name, "size": saved_size,
        })

    def _handle_delete(self, name: str):
        store = getattr(self.server, "_store", None)
        if store is None:
            return self._json(500, {"result": "error", "message": "no library"})
        safe = _safe_name(name)
        if not safe:
            return self._json(400, {"result": "error", "message": "bad filename"})
        target = store.library_dir / safe
        if not target.exists():
            return self._json(404, {"result": "error", "message": "not found"})
        try:
            target.unlink()
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})
        logger.info(f"midi_band webui: deleted {safe}")
        return self._json(200, {"result": "ok", "deleted": safe})

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except Exception:
            length = 0
        if length <= 0:
            return {}
        try:
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8")) or {}
        except Exception:
            return {}

    def _store(self):
        return getattr(self.server, "_store", None)

    def _server_obj(self):
        store = self._store()
        if store is None:
            return None
        return getattr(store, "band_server", None)

    def _handle_status(self):
        store = self._store()
        if store is None:
            return self._json(500, {"result": "error", "message": "no library"})
        srv = self._server_obj()
        out = {
            "result": "ok",
            "instance": store.instance_name,
            "role": "host" if srv is not None else "client",
        }
        if srv is None:
            return self._json(200, out)
        try:
            info = srv.loaded_info()
            ps = srv.active_status()
            out.update({
                "mode": info.get("mode"),
                "song": ps.get("song") or info.get("song"),
                "song_label": srv.song_display_label() or None,
                "tracks": info.get("tracks"),
                "host_tracks": info.get("host_tracks"),
                "assignments": info.get("assignments"),
                "track_programs": info.get("track_programs"),
                "duration": ps.get("duration") or info.get("duration"),
                "position": ps.get("position"),
                "playing": ps.get("playing"),
                "paused": ps.get("paused"),
                "gain": ps.get("gain"),
                "in_count_in": ps.get("in_count_in"),
                "count_in_remaining": ps.get("count_in_remaining"),
                "members": [srv.instance_name] + srv.list_clients(),
                "has_soundfont": ps.get("has_soundfont"),
                "parse_mode": info.get("parse_mode"),
                "resolved_parse_mode": info.get("resolved_parse_mode"),
                "looping": bool(ps.get("looping") or info.get("looping")),
                "genesis": srv.genesis_settings(),
            })
            vgm = info.get("vgm") or None
            if vgm:
                out["vgm"] = {k: vgm.get(k) for k in ("title", "game", "author", "system")}
            try:
                ts = srv.tone_status()
                out["tone_on"] = bool(ts.get("on"))
                out["tone_gain"] = ts.get("gain")
            except Exception:
                pass
        except Exception as e:
            out["error"] = str(e)
        return self._json(200, out)

    def _handle_sync(self):
        store = self._store()
        if store is None:
            return self._json(500, {"result": "error", "message": "no library"})
        srv = self._server_obj()
        if srv is None:
            return self._json(200, {
                "result": "ok",
                "role": "client",
                "instance": store.instance_name,
                "message": "sync stats are only visible from the band host",
            })
        try:
            data = srv.get_sync_status()
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})
        data["result"] = "ok"
        data["role"] = "host"
        return self._json(200, data)

    def _handle_load(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "this instance is not a band host"})
        body = self._read_json()
        title = str(body.get("title") or "").strip()
        if not title:
            return self._json(400, {"result": "error", "message": "title required"})
        try:
            res = srv.load_song(title)
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})
        return self._json(200, res)

    def _handle_assign(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        body = self._read_json()
        host_tracks = body.get("host_tracks") or []
        client_assignments = body.get("client_assignments") or {}
        if not isinstance(host_tracks, list) or not isinstance(client_assignments, dict):
            return self._json(400, {
                "result": "error",
                "message": "host_tracks must be a list and client_assignments an object",
            })
        try:
            res = srv.assign_tracks(list(host_tracks), client_assignments)
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})
        return self._json(200, res)

    def _handle_presets_list(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(200, {"result": "ok", "role": "client", "presets": []})
        try:
            return self._json(200, srv.list_presets())
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_preset_save(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        name = str(self._read_json().get("name") or "").strip()
        if not name:
            return self._json(400, {"result": "error", "message": "name required"})
        try:
            return self._json(200, srv.save_preset(name))
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_preset_load(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        body = self._read_json()
        name = str(body.get("name") or "").strip()
        force = bool(body.get("force"))
        if not name:
            return self._json(400, {"result": "error", "message": "name required"})
        try:
            return self._json(200, srv.load_preset(name, force))
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_preset_delete(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        name = str(self._read_json().get("name") or "").strip()
        if not name:
            return self._json(400, {"result": "error", "message": "name required"})
        try:
            return self._json(200, srv.delete_preset(name))
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_song_rename(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        body = self._read_json()
        name = str(body.get("name") or "").strip()
        display = str(body.get("display") or "")
        if not name:
            return self._json(400, {"result": "error", "message": "name required"})
        try:
            return self._json(200, srv.rename_song(name, display))
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_parse_mode(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        mode = str(self._read_json().get("mode") or "auto").strip()
        try:
            return self._json(200, srv.set_parse_mode(mode))
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_preset_rename(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        body = self._read_json()
        old = str(body.get("old") or "").strip()
        new = str(body.get("name") or body.get("new") or "").strip()
        if not old or not new:
            return self._json(400, {"result": "error", "message": "old and new names required"})
        try:
            return self._json(200, srv.rename_preset(old, new))
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_volume(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        body = self._read_json()
        try:
            level = float(body.get("level"))
        except Exception:
            return self._json(400, {"result": "error", "message": "level must be a number"})
        return self._call_async("set_volume", level)

    def _handle_track_instrument(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        body = self._read_json()
        try:
            index = int(body.get("index"))
        except Exception:
            return self._json(400, {"result": "error", "message": "index must be a number"})
        program = body.get("program")
        bank = body.get("bank", 0)
        try:
            return self._json(200, srv.set_track_instrument(index, program, bank))
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_soundfont(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(200, {"result": "ok", "role": "client",
                                    "presets": [], "has_soundfont": False})
        try:
            presets = srv.list_soundfont_presets()
            ps = srv.player.status()
            return self._json(200, {
                "result": "ok",
                "role": "host",
                "presets": presets,
                "has_soundfont": bool(ps.get("has_soundfont")),
                "engine": srv.genesis_settings().get("engine"),
            })
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_conductor_reset(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        try:
            return self._json(200, srv.conductor_reset())
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_conductor_stream(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        body = self._read_json()
        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            return self._json(400, {"result": "error", "message": "prompt required"})
        loop = getattr(srv, "_loop", None)
        if loop is None or not loop.is_running():
            return self._json(503, {"result": "error", "message": "band server not running"})
        q: "queue.Queue" = queue.Queue()
        sentinel = object()

        async def _run():
            # drive the conductor generator on the band loop, hand each event
            # over to this request thread through the queue
            try:
                async for ev in srv.ai_conduct_stream(prompt):
                    q.put(ev)
            except Exception as e:
                q.put({"type": "error", "message": str(e)})
            finally:
                q.put(sentinel)

        try:
            asyncio.run_coroutine_threadsafe(_run(), loop)
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        try:
            while True:
                ev = q.get()
                if ev is sentinel:
                    break
                self.wfile.write((json.dumps(ev) + "\n").encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            logger.debug(f"midi_band webui: conductor stream error: {e}")

    def _handle_soundcheck(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        body = self._read_json()
        try:
            dur = float(body.get("duration") or 10.0)
        except Exception:
            dur = 10.0
        try:
            bpm = float(body.get("bpm") or 120.0)
        except Exception:
            bpm = 120.0
        return self._call_async("soundcheck", dur, bpm)

    def _handle_tone(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        body = self._read_json()
        on = bool(body.get("on"))
        gain = body.get("gain")
        if gain is not None:
            try:
                gain = float(gain)
            except (TypeError, ValueError):
                gain = None
        return self._call_async("set_tone", on, gain)

    # ----- audio band mode -----

    def _query(self) -> dict:
        try:
            return parse_qs(urlparse(self.path).query)
        except Exception:
            return {}

    def _handle_mode_get(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(200, {"result": "ok", "role": "client", "mode": "midi"})
        return self._json(200, {"result": "ok", "mode": srv.get_mode()})

    def _handle_mode_set(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        mode = str(self._read_json().get("mode") or "").strip()
        try:
            return self._json(200, srv.set_mode(mode))
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_load_audio(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        title = str(self._read_json().get("title") or "").strip()
        if not title:
            return self._json(400, {"result": "error", "message": "title required"})
        try:
            return self._json(200, srv.load_audio_song(title))
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_audio_list(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(200, {"result": "ok", "role": "client", "songs": []})
        try:
            songs = srv.list_audio_songs()
            detailed = [srv.audio_song_info(s["name"]) or s for s in songs]
            return self._json(200, {"result": "ok", "songs": detailed})
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_audio_create(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        name = str(self._read_json().get("name") or "").strip()
        if not name:
            return self._json(400, {"result": "error", "message": "name required"})
        try:
            return self._json(200, srv.create_audio_song(name))
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_audio_rename_stem(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        body = self._read_json()
        song = str(body.get("song") or "").strip()
        label = str(body.get("label") or "").strip()
        try:
            index = int(body.get("index"))
        except Exception:
            return self._json(400, {"result": "error", "message": "index must be a number"})
        try:
            return self._json(200, srv.rename_audio_stem(song, index, label))
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_audio_delete_stem(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        body = self._read_json()
        song = str(body.get("song") or "").strip()
        try:
            index = int(body.get("index"))
        except Exception:
            return self._json(400, {"result": "error", "message": "index must be a number"})
        try:
            return self._json(200, srv.delete_audio_stem(song, index))
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_audio_delete_song(self, name: str):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        try:
            return self._json(200, srv.delete_audio_song(name))
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_audio_upload(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        song = ""
        q = self._query().get("song")
        if q:
            song = unquote(q[0])
        if not song:
            return self._json(400, {"result": "error", "message": "song required"})
        ctype = self.headers.get("Content-Type", "")
        m = re.search(r"boundary=([^\s;]+)", ctype)
        if not m:
            return self._json(400, {"result": "error", "message": "no multipart boundary"})
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except Exception:
            length = 0
        if length <= 0 or length > AUDIO_MAX_UPLOAD:
            return self._json(413, {"result": "error", "message": "upload too large or empty"})
        body = self.rfile.read(length)
        boundary = ("--" + m.group(1)).encode("utf-8")
        for part in body.split(boundary):
            part = part.strip(b"\r\n")
            if not part or part == b"--":
                continue
            head, _, content = part.partition(b"\r\n\r\n")
            headers = head.decode("utf-8", "replace")
            disp = re.search(r'filename="([^"]+)"', headers, re.IGNORECASE)
            if not disp:
                continue
            raw_name = disp.group(1).replace("\\", "/").split("/")[-1].strip()
            data = content[:-2] if content.endswith(b"\r\n") else content
            try:
                res = srv.add_audio_stem(song, raw_name, data)
            except Exception as e:
                return self._json(500, {"result": "error", "message": str(e)})
            return self._json(200, res)
        return self._json(400, {"result": "error", "message": "no file in request"})

    # ----- vgm band mode -----

    def _handle_vgm_list(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(200, {"result": "ok", "role": "client", "songs": []})
        try:
            lib = srv.vgm_library
            return self._json(200, {
                "result": "ok",
                "songs": srv.list_vgm_songs(),
                "library": str(lib.root) if lib is not None else None,
            })
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_vgm_upload(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        ctype = self.headers.get("Content-Type", "")
        m = re.search(r"boundary=([^\s;]+)", ctype)
        if not m:
            return self._json(400, {"result": "error", "message": "no multipart boundary"})
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except Exception:
            length = 0
        if length <= 0 or length > VGM_MAX_UPLOAD:
            return self._json(413, {"result": "error", "message": "upload too large or empty"})
        body = self.rfile.read(length)
        boundary = ("--" + m.group(1)).encode("utf-8")
        for part in body.split(boundary):
            part = part.strip(b"\r\n")
            if not part or part == b"--":
                continue
            head, _, content = part.partition(b"\r\n\r\n")
            disp = re.search(r'filename="([^"]+)"', head.decode("utf-8", "replace"), re.IGNORECASE)
            if not disp:
                continue
            raw_name = disp.group(1).replace("\\", "/").split("/")[-1].strip()
            data = content[:-2] if content.endswith(b"\r\n") else content
            try:
                res = srv.add_vgm(raw_name, data)
            except Exception as e:
                return self._json(500, {"result": "error", "message": str(e)})
            if res.get("result") == "ok":
                logger.info(f"midi_band webui: saved vgm {res.get('name')} ({len(data)} bytes)")
            return self._json(200 if res.get("result") == "ok" else 400, res)
        return self._json(400, {"result": "error", "message": "no file in request"})

    def _handle_vgm_delete(self, name: str):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        try:
            res = srv.delete_vgm(name)
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})
        return self._json(200 if res.get("result") == "ok" else 404, res)

    def _handle_load_vgm(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        title = str(self._read_json().get("title") or "").strip()
        if not title:
            return self._json(400, {"result": "error", "message": "title required"})
        try:
            return self._json(200, srv.load_vgm_song(title))
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_genesis_get(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(200, {"result": "ok", "role": "client"})
        out = srv.genesis_settings()
        out["result"] = "ok"
        return self._json(200, out)

    def _handle_genesis_set(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        try:
            return self._json(200, srv.set_genesis_settings(self._read_json()))
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})

    def _handle_levels(self):
        srv = self._server_obj()
        if srv is None:
            return self._json(200, {"result": "ok", "channels": [], "levels": []})
        out = srv.levels()
        out["result"] = "ok"
        return self._json(200, out)

    def _handle_stem(self):
        srv = self._server_obj()
        if srv is None:
            return self.send_error(404)
        q = self._query()
        song = unquote(q.get("song", [""])[0])
        try:
            index = int(q.get("index", ["-1"])[0])
        except Exception:
            return self.send_error(400)
        if not song:
            return self.send_error(400)
        try:
            path = srv.audio_stem_path(song, index)
        except Exception:
            path = None
        if path is None or not path.is_file():
            return self.send_error(404)
        ct = CONTENT_TYPES.get(path.suffix.lower(), "application/octet-stream")
        try:
            size = path.stat().st_size
            self.send_response(200)
            self.send_header("Content-Type", ct)
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            with path.open("rb") as f:
                for chunk in iter(lambda: f.read(1 << 16), b""):
                    self.wfile.write(chunk)
        except Exception as e:
            logger.debug(f"midi_band webui: stem stream error: {e}")

    def _call_async(self, method_name: str, *args: Any):
        """Invoke an async method on the band server from this thread by
        bouncing the coroutine onto the server's asyncio loop."""
        srv = self._server_obj()
        if srv is None:
            return self._json(400, {"result": "error", "message": "host only"})
        # auto_assign is sync, special-case it
        if method_name == "auto_assign_sync":
            try:
                return self._json(200, srv.auto_assign())
            except Exception as e:
                return self._json(500, {"result": "error", "message": str(e)})
        method = getattr(srv, method_name, None)
        if method is None:
            return self._json(500, {"result": "error", "message": f"unknown method {method_name}"})
        loop = getattr(srv, "_loop", None)
        if loop is None or not loop.is_running():
            return self._json(503, {"result": "error", "message": "band server not running"})
        try:
            fut = asyncio.run_coroutine_threadsafe(method(*args), loop)
            res = fut.result(timeout=10.0)
        except Exception as e:
            return self._json(500, {"result": "error", "message": str(e)})
        return self._json(200, res or {"result": "ok"})


class _Store:
    def __init__(self, library_dir: Path, instance_name: str, band_server=None):
        self.library_dir = library_dir
        self.instance_name = instance_name
        self.band_server = band_server


class WebUiServer:
    def __init__(self, bind: str, port: int, library_dir: Path, instance_name: str,
                 band_server=None):
        self.bind = bind or "0.0.0.0"
        self.port = int(port)
        self.library_dir = Path(library_dir)
        self.instance_name = instance_name or "gabriel"
        self.band_server = band_server
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    def start(self) -> bool:
        if self._httpd is not None:
            return True
        try:
            self._httpd = ThreadingHTTPServer((self.bind, self.port), _Handler)
        except Exception as e:
            logger.error(f"midi_band webui: bind {self.bind}:{self.port} failed: {e}")
            self._httpd = None
            return False
        self._httpd._store = _Store(  # type: ignore[attr-defined]
            self.library_dir, self.instance_name, self.band_server,
        )
        self._thread = threading.Thread(target=self._httpd.serve_forever,
                                        name="midi_band-webui", daemon=True)
        self._thread.start()
        logger.info(f"midi_band: webui on http://{self.bind}:{self.port}")
        return True

    def stop(self):
        if self._httpd is None:
            return
        try:
            self._httpd.shutdown()
        except Exception:
            pass
        try:
            self._httpd.server_close()
        except Exception:
            pass
        self._httpd = None
        self._thread = None
