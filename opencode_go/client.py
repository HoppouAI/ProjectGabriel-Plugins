"""OpenCode Go endpoints, headers, and a model table filled in by probing the live gateway."""

from __future__ import annotations

import json
import logging
import uuid
from collections import namedtuple

logger = logging.getLogger("plugin.opencode_go")

OPENCODE_HOST = "opencode.ai"
GO_CHAT_BASE = "https://opencode.ai/inference/go/openai/v1"
ZEN_CHAT_BASE = "https://opencode.ai/inference/openai/v1"
GO_MODELS_URL = "https://opencode.ai/inference/go/v1/models"
ZEN_MODELS_URL = "https://opencode.ai/inference/v1/models"

# required on every request since 2026/09/05, the gateway 400s MissingSessionID without it
SESSION_HEADER = "x-opencode-session"
CLIENT_HEADER = "x-opencode-client"

# cost is dollars per million tokens, -1 unknown. locked_thinking 400s if thinking is turned off
Model = namedtuple("Model", "context cost_in cost_out vision reasoning chat_ok no_temperature locked_thinking")

UNKNOWN_COST = -1.0

OPENCODE_GO_MODELS: dict[str, Model] = {
    "beam-free": Model(1048576, 0.0, 0.0, False, True, True, False, True),
    "claude-haiku-5-5": Model(1000000, 0.1, 0.5, True, True, False, False, False),
    "deepseek-v4-pro": Model(1000000, 0.66, 1.98, False, True, True, False, False),
    "deepseek-v4.1-flash": Model(1000000, 0.15, 0.6, True, True, True, False, False),
    "gemini-4-argon-contributor": Model(1048576, 4.0, 20.0, True, True, False, False, False),
    "glm-5.1": Model(0, UNKNOWN_COST, UNKNOWN_COST, False, True, True, False, True),
    "glm-5.2": Model(1000000, 1.4, 4.4, False, True, True, False, True),
    "glm-5.3": Model(1000000, 1.4, 4.4, False, True, True, False, True),
    "glm-5.3-flash": Model(1000000, 0.15, 0.5, True, True, True, False, True),
    "gpt-5.6-luna": Model(1050000, 0.2, 1.2, True, True, False, False, False),
    "gpt-6-luna": Model(1050000, 0.1, 0.5, True, True, False, False, False),
    "grok-4.6": Model(0, UNKNOWN_COST, UNKNOWN_COST, False, True, False, False, False),
    "grok-4.7": Model(500000, 2.0, 6.0, True, True, False, False, False),
    "hy3": Model(256000, 0.14, 0.58, False, True, True, False, False),
    "hy4-preview": Model(1024000, 0.834, 2.501, False, True, True, False, False),
    "kimi-k2.6": Model(0, UNKNOWN_COST, UNKNOWN_COST, False, True, True, False, False),
    "kimi-k2.7-code": Model(262144, 0.95, 4.0, True, True, True, True, True),
    "kimi-k3": Model(1048576, 3.0, 15.0, True, True, True, False, False),
    "longcat-2.0": Model(1000000, 0.3, 1.2, False, True, True, False, False),
    "longcat-2.5-preview-free": Model(1000000, 0.0, 0.0, True, True, True, False, False),
    "mimo-v2.5": Model(1000000, 0.14, 0.28, True, True, True, False, False),
    "mimo-v2.5-pro": Model(1048576, 0.435, 0.87, True, True, True, False, False),
    "mimo-v2.6-flash": Model(1048576, 0.14, 0.28, True, True, True, False, False),
    "mimo-v2.6-pro": Model(1048576, 0.435, 0.87, True, True, True, False, False),
    "minimax-m2.5": Model(0, UNKNOWN_COST, UNKNOWN_COST, False, True, True, False, True),
    "minimax-m2.7": Model(204800, 0.3, 1.2, False, True, False, False, False),
    "minimax-m3": Model(1000000, 0.3, 1.2, False, True, True, False, False),
    "muse-spark-1.2-contributor": Model(1048576, 0.1, 0.2, True, True, False, False, False),
    "muse-spark-1.3-contributor": Model(1048576, 0.1, 0.2, True, True, False, False, False),
    "omen-alpha": Model(0, UNKNOWN_COST, UNKNOWN_COST, False, True, True, False, False),
    "qwen3.6-plus": Model(0, UNKNOWN_COST, UNKNOWN_COST, False, True, True, False, False),
    "qwen3.7-max": Model(0, UNKNOWN_COST, UNKNOWN_COST, False, True, True, False, False),
    "qwen3.7-plus": Model(1000000, 0.4, 1.6, True, True, True, False, False),
    "qwen3.8-flash": Model(1000000, 0.15, 0.47, True, True, True, False, False),
    "qwen3.8-max": Model(1000000, 2.0, 6.0, True, True, True, False, False),
    "space-bunny": Model(1048576, 0.15, 0.6, True, True, True, False, True),
    "step-5-preview": Model(1000000, 1.0, 2.7, True, True, True, False, False),
}

# free to run on a Go plan, no per token charge while the promo lasts
FREE_WITH_GO = frozenset(
    name for name, m in OPENCODE_GO_MODELS.items()
    if m.cost_in == 0.0 and m.cost_out == 0.0
)

# deepseek thinks by default here and wants the thinking replayed, like the ai-sdk clients do
REPLAY_PREFIXES = ("deepseek",)

# the gateway takes these names, anything else 400s
REASONING_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
# what a config file is allowed to say, mapped onto the above ("off" 400s)
EFFORT_ALIASES = {"off": "none", "disabled": "none", "false": "none"}


def is_opencode_url(url: str | None) -> bool:
    if not url:
        return False
    return OPENCODE_HOST in str(url).lower()


def is_go_url(url: str | None) -> bool:
    if not url:
        return False
    text = str(url).lower()
    return OPENCODE_HOST in text and "/go/" in text


def model_info(model_id: str | None) -> Model | None:
    if not model_id:
        return None
    return OPENCODE_GO_MODELS.get(str(model_id).strip())


def model_supports(model_id: str | None, flag: str) -> bool:
    """Unknown models say yes, we have no grounds to drop anything."""
    info = model_info(model_id)
    if info is None:
        return True
    if flag == "temperature":
        return not info.no_temperature
    if flag == "vision":
        return info.vision
    if flag == "reasoning":
        return info.reasoning
    if flag == "disable_thinking":
        return not info.locked_thinking
    return True


def chat_usable(model_id: str | None) -> bool:
    info = model_info(model_id)
    return True if info is None else info.chat_ok


def unusable_reason(model_id: str | None) -> str:
    return "OpenCode only serves it over a different protocol than the plain chat one"


def needs_reasoning_replay(model_id: str | None, mode: str = "auto") -> bool:
    mode = (mode or "auto").lower()
    if mode == "always":
        return True
    if mode == "never":
        return False
    if not model_id:
        return False
    name = str(model_id).strip().lower()
    if not name.startswith(REPLAY_PREFIXES):
        return False
    info = model_info(name)
    return True if info is None else info.reasoning


def normalize_effort(value: str | None) -> str | None:
    """Map a config value onto one the gateway accepts, None means drop it."""
    if value is None:
        return None
    text = str(value).strip().lower()
    if not text:
        return None
    text = EFFORT_ALIASES.get(text, text)
    return text if text in REASONING_EFFORTS else None


def build_headers(api_key: str, session_id: str, user_agent: str) -> dict:
    """What the gateway asks third party clients for: a real UA and a stable session id."""
    headers = {
        SESSION_HEADER: session_id,
        CLIENT_HEADER: "project-gabriel",
        "User-Agent": user_agent,
        "Content-Type": "application/json",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def new_session_id() -> str:
    # session-<uuid> is the shape the gateway accepted on the wire
    return f"session-{uuid.uuid4()}"


class SessionStore:
    """Remembers the routing session id so cache affinity survives a restart."""

    def __init__(self, path):
        self.path = path
        self._id: str | None = None

    def get(self) -> str:
        if self._id:
            return self._id
        try:
            if self.path.exists():
                data = json.loads(self.path.read_text(encoding="utf-8"))
                sid = (data or {}).get("session_id")
                if sid:
                    self._id = str(sid)
                    return self._id
        except Exception as e:
            logger.warning(f"could not read saved session id: {e}")
        self._id = new_session_id()
        self.save()
        return self._id

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"session_id": self._id}, indent=1), encoding="utf-8")
        except Exception as e:
            logger.warning(f"could not save session id: {e}")

    def rotate(self) -> str:
        self._id = new_session_id()
        self.save()
        return self._id


_ERR_HINTS = (
    ("api_key_expired", "your OpenCode key has expired. make a new one in the OpenCode console and paste it into the api_key line under local, then llm, in config/secrets.yml"),
    ("MissingSessionID", "OpenCode refused the request because the routing session header was missing. restart Gabriel so the opencode_go plugin can attach it again"),
    ("ModelProtocolUnsupported", "that model does not speak the plain chat protocol, so Gabriel cannot use it. ask for a different model"),
    ("FreeTierError", "that model's free tier only works inside the OpenCode app itself. pick one of the free-with-Go models instead"),
    ("free tier can only be used", "that model's free tier only works inside the OpenCode app itself. pick one of the free-with-Go models instead"),
    ("model_coming_soon", "OpenCode has that model switched off on their side right now, try again in a bit or use another one"),
    ("Model is unavailable", "OpenCode does not have that model. ask for one from the list instead"),
    ("invalid_request_error", "OpenCode turned that request down, the log has the details"),
    ("insufficient", "your OpenCode balance is empty, top it up in the console"),
    ("rate limit", "OpenCode is rate limiting you, give it a moment"),
)


def translate_error(message: str) -> str:
    """Turn a raw gateway body into something short enough for a chatbox line."""
    text = message or ""
    lowered = text.lower()
    for needle, hint in _ERR_HINTS:
        if needle.lower() in lowered:
            return f"OpenCode: {hint}"
    return text


def live_model_ids(base_url: str, api_key: str, session_id: str, user_agent: str, timeout: float = 15.0) -> list[str] | None:
    """Ask the gateway what this account can actually run. None on any failure."""
    try:
        import httpx
    except Exception:
        return None
    url = GO_MODELS_URL if is_go_url(base_url) else ZEN_MODELS_URL
    try:
        r = httpx.get(url, headers=build_headers(api_key, session_id, user_agent), timeout=timeout)
        if r.status_code != 200:
            logger.debug(f"model list returned {r.status_code}: {r.text[:160]}")
            return None
        payload = r.json()
    except Exception as e:
        logger.debug(f"model list failed: {e}")
        return None
    rows = payload.get("data") if isinstance(payload, dict) else payload
    if isinstance(rows, dict):
        rows = list(rows.keys())
    ids = []
    for row in rows or []:
        if isinstance(row, str):
            ids.append(row)
        elif isinstance(row, dict) and row.get("id"):
            ids.append(str(row["id"]))
    return ids or None
