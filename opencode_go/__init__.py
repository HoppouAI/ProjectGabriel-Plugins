"""Runs Gabriel's local backend brain through OpenCode Go (or Zen), see the README."""
import logging

from src.plugins import Plugin, PluginContext

from . import client as oc
from . import patch
from .tools import OpenCodeTools

logger = logging.getLogger("plugin.opencode_go")


class OpenCodeGoPlugin(Plugin):
    name = "opencode_go"
    version = "0.1.0"
    api_version = 4
    description = "Runs the local backend on OpenCode Go / Zen (session header + model picking)"
    author = "HoppouAI"

    def setup(self, ctx: PluginContext):
        self.ctx = ctx
        cfg = ctx.plugin_config() or {}
        store = oc.SessionStore(ctx.data_dir() / "session.json")
        session_id = str(cfg.get("session_id") or "").strip() or store.get()
        patch.install({**cfg, "session_id": session_id})
        OpenCodeTools._cfg = cfg
        ctx.register_tool(OpenCodeTools)
        ctx.subscribe("startup", self._on_startup)
        ctx.logger.info(f"opencode_go ready, routing session {session_id}")

    def teardown(self, ctx: PluginContext):
        patch.uninstall()

    def _on_startup(self):
        OpenCodeTools._session = self.ctx.session
        config = self.ctx.config
        if config is None:
            return
        backend = config.get("backend", default="gemini_live")
        base_url = config.get("local", "llm", "base_url", default="")
        model = config.get("local", "llm", "model", default="")
        if backend != "local":
            self.ctx.logger.info("backend is not 'local', opencode_go has nothing to do")
            return
        if not oc.is_opencode_url(base_url):
            self.ctx.logger.info(
                f"local backend is pointed at {base_url or 'some other server'}, not an OpenCode "
                f"one, so opencode_go is idle"
            )
            return
        self.ctx.logger.info(f"local backend brain: {model} via {base_url}")
        if not oc.chat_usable(model):
            self.ctx.logger.warning(
                f"model '{model}' is one OpenCode will not serve over plain chat, Gabriel will get "
                f"a protocol error from it. use a chat model like deepseek-v4.1-flash or glm-5.3-flash"
            )
        elif oc.model_info(model) is None:
            self.ctx.logger.warning(f"model '{model}' is not in the known OpenCode Go list")
        if not oc.model_supports(model, "temperature"):
            self.ctx.logger.info(
                f"'{model}' does not take temperature, opencode_go drops it for you"
            )
        effort = config.get("local", "llm", "reasoning_effort", default="") or ""
        if str(effort).strip().lower() in oc.EFFORT_ALIASES:
            wanted = oc.normalize_effort(effort)
            if wanted == "none" and not oc.model_supports(model, "disable_thinking"):
                self.ctx.logger.info(
                    f"'{model}' is thinking-only, so reasoning_effort '{effort}' is dropped"
                )
            else:
                self.ctx.logger.info(
                    f"reasoning_effort '{effort}' becomes '{wanted}', the gateway does not know "
                    f"the first one"
                )
        if oc.needs_reasoning_replay(model, patch.STATE["replay_mode"]):
            self.ctx.logger.info(f"'{model}' wants its thinking text replayed, opencode_go does that")


plugin = OpenCodeGoPlugin
