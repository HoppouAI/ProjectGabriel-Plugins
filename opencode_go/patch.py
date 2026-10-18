"""Makes Gabriel's local backend talk to the opencode.ai gateway correctly.

Wraps the one LMStudioClient the local session builds so the routing session
header goes out, thinking fields and reasoning params are fixed per model, and
deepseek gets its thinking text replayed. Nothing is forked, nothing is proxied.
"""

from __future__ import annotations

import logging

from . import client as oc

logger = logging.getLogger("plugin.opencode_go")

_ORIG: dict = {}
_PATCHED = False
_CLIENT = None
# (message list, turn start index, thinking text) waiting for the request that carries it back
_PENDING: list = []

STATE = {
    "session_id": "",
    "user_agent": "project-gabriel/1.0",
    "api_key": "",
    "replay_mode": "auto",
    "strip_params": True,
    "normalize_reasoning": True,
}


def get_client():
    """The live local LLM client, so other code can read or retune the model."""
    return _CLIENT


def install(cfg: dict) -> bool:
    """Patch the local LLM client. Safe to call twice, returns True when
    the patch is in place afterwards."""
    global _PATCHED
    STATE.update({
        "session_id": str(cfg.get("session_id") or STATE["session_id"] or oc.new_session_id()),
        "user_agent": str(cfg.get("user_agent") or STATE["user_agent"]),
        "api_key": str(cfg.get("api_key") or ""),
        "replay_mode": str(cfg.get("reasoning_replay") or "auto").lower(),
        "strip_params": bool(cfg.get("strip_unsupported_params", True)),
        "normalize_reasoning": bool(cfg.get("normalize_reasoning_field", True)),
    })
    if _PATCHED:
        return True
    try:
        from src.local_live.llm import LMStudioClient
    except Exception as e:
        logger.error(f"local backend llm client not importable, nothing to patch: {e}")
        return False

    _ORIG["start"] = LMStudioClient.start
    _ORIG["stream_turn"] = LMStudioClient.stream_turn

    async def start(self):
        await _ORIG["start"](self)
        _attach(self)

    async def stream_turn(self, messages, tools=None):
        global _CLIENT
        if not oc.is_opencode_url(getattr(self, "_base_url", "")):
            async for event in _ORIG["stream_turn"](self, messages, tools=tools):
                yield event
            return
        _CLIENT = self
        _attach(self)
        start_index = len(messages)
        _prepare_messages(messages, getattr(self, "_model", ""))
        thoughts: list[str] = []
        async for event in _ORIG["stream_turn"](self, messages, tools=tools):
            etype = event.get("type")
            if etype == "thought":
                thoughts.append(event.get("delta") or "")
            elif etype == "error":
                event = dict(event)
                event["message"] = oc.translate_error(event.get("message", ""))
            yield event
        text = "".join(thoughts).strip()
        if text and oc.needs_reasoning_replay(getattr(self, "_model", ""), STATE["replay_mode"]):
            _remember(messages, start_index, text)

    LMStudioClient.start = start
    LMStudioClient.stream_turn = stream_turn
    LMStudioClient._opencode_go_patched = True
    _PATCHED = True
    logger.debug("local llm client patched")
    return True


def uninstall():
    global _PATCHED, _CLIENT
    if not _PATCHED:
        return
    try:
        from src.local_live.llm import LMStudioClient
        if _ORIG.get("start"):
            LMStudioClient.start = _ORIG["start"]
        if _ORIG.get("stream_turn"):
            LMStudioClient.stream_turn = _ORIG["stream_turn"]
        if hasattr(LMStudioClient, "_opencode_go_patched"):
            del LMStudioClient._opencode_go_patched
    except Exception as e:
        logger.warning(f"could not restore the llm client: {e}")
    _PATCHED = False
    _CLIENT = None
    _PENDING.clear()


class _RewrittenLines:
    """Response wrapper so aiter_lines gets fixed lines, everything else delegates."""

    def __init__(self, resp, fix):
        self._resp = resp
        self._fix = fix

    def __getattr__(self, name):
        return getattr(self._resp, name)

    async def aiter_lines(self):
        async for line in self._resp.aiter_lines():
            yield self._fix(line)


class _RewritingStream:
    """The async context manager httpx hands back, with the response run through the fixer."""

    def __init__(self, cm, fix):
        self._cm = cm
        self._fix = fix

    async def __aenter__(self):
        return _RewrittenLines(await self._cm.__aenter__(), self._fix)

    async def __aexit__(self, *exc):
        return await self._cm.__aexit__(*exc)

    def __getattr__(self, name):
        return getattr(self._cm, name)


def _fix_reasoning_line(line: str) -> str:
    """kimi/hy3/mimo stream thinking as `reasoning`, the host only reads reasoning_content."""
    if '"reasoning_content"' in line or '"reasoning"' not in line:
        return line
    return line.replace('"reasoning":', '"reasoning_content":')


def _attach(llm) -> None:
    """Headers and filters on the http client, re-run every stream so late clients get fixed."""
    if not oc.is_opencode_url(getattr(llm, "_base_url", "")):
        return
    http = getattr(llm, "_client", None)
    if http is None:
        return
    http.headers[oc.SESSION_HEADER] = STATE["session_id"]
    http.headers[oc.CLIENT_HEADER] = "project-gabriel"
    http.headers["User-Agent"] = STATE["user_agent"]
    if STATE["api_key"]:
        # lets the key live in the plugin block instead of the local section
        http.headers["Authorization"] = f"Bearer {STATE['api_key']}"
    if getattr(http, "_opencode_go_filter", False):
        return
    original_stream = http.stream

    def filtered_stream(method, url, **kwargs):
        payload = kwargs.get("json")
        if isinstance(payload, dict):
            _filter_payload(llm, payload)
        cm = original_stream(method, url, **kwargs)
        if STATE["normalize_reasoning"]:
            return _RewritingStream(cm, _fix_reasoning_line)
        return cm

    http.stream = filtered_stream
    http._opencode_go_filter = True


def _filter_payload(llm, payload: dict) -> None:
    if not STATE["strip_params"]:
        return
    model = payload.get("model") or getattr(llm, "_model", "")
    if not oc.model_supports(model, "temperature"):
        # kimi k2.7 code is the one that actually 400s on this
        payload.pop("temperature", None)
        payload.pop("top_p", None)
    if "reasoning_effort" in payload:
        effort = None
        if oc.model_supports(model, "reasoning"):
            effort = oc.normalize_effort(payload.get("reasoning_effort"))
        if effort == "none" and not oc.model_supports(model, "disable_thinking"):
            # glm and kimi k2.7 are thinking-only, they 400 rather than ignore it
            effort = None
        # "off" is not a value the gateway knows, "none" is what it wants
        if effort is None:
            payload.pop("reasoning_effort", None)
        else:
            payload["reasoning_effort"] = effort


def _remember(messages, start_index: int, text: str) -> None:
    """Hold thinking text for the next request on this same message list."""
    _PENDING[:] = [entry for entry in _PENDING if entry[0] is not messages]
    _PENDING.append((messages, start_index, text))
    del _PENDING[:-3]


def _prepare_messages(messages, model: str) -> None:
    """Replay deepseek thinking on assistant turns, strip the field for everyone else."""
    need = oc.needs_reasoning_replay(model, STATE["replay_mode"])
    captured = None
    for index, entry in enumerate(_PENDING):
        if entry[0] is messages:
            captured = _PENDING.pop(index)
            break
    _PENDING[:] = [entry for entry in _PENDING if entry[0] is messages]
    if not need:
        for message in messages:
            if isinstance(message, dict) and message.get("role") == "assistant":
                message.pop("reasoning_content", None)
        return
    slot = captured[1] if captured else -1
    handed_over = False
    for index, message in enumerate(messages):
        if not isinstance(message, dict) or message.get("role") != "assistant":
            continue
        if "reasoning_content" in message:
            continue
        if captured and not handed_over and index >= slot:
            message["reasoning_content"] = captured[2]
            handed_over = True
        else:
            message["reasoning_content"] = ""
