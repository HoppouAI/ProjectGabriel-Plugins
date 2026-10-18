"""Tools that let Gabriel look at, and pick, the model his own replies run on."""

from __future__ import annotations

import asyncio
import logging

from google.genai import types

from src.tools._base import BaseTool

from . import client as oc
from . import patch

logger = logging.getLogger("plugin.opencode_go")


def _tags(model_id: str) -> str:
    info = oc.model_info(model_id)
    if info is None:
        return "not in the known list, should still work"
    bits = []
    if model_id in oc.FREE_WITH_GO:
        bits.append("free")
    elif info.cost_in == oc.UNKNOWN_COST:
        pass
    elif info.cost_in <= 0.35:
        bits.append("cheap")
    if info.vision:
        bits.append("sees screenshots")
    if info.context and info.context >= 1000000:
        bits.append("1M context")
    if info.locked_thinking:
        bits.append("always thinks")
    return ", ".join(bits) if bits else "standard"


class OpenCodeTools(BaseTool):
    tool_key = "opencode_go"
    # filled in by the plugin before registering
    _cfg: dict = {}
    _session = None

    def declarations(self, config=None):
        return [
            types.FunctionDeclaration(
                name="switchOpenCodeModel",
                description=(
                    "Switch which model your own thinking and replies run on through the "
                    "OpenCode gateway. Takes effect on your next reply and lasts until "
                    "Gabriel restarts. Use it when someone asks you to run on a different "
                    "model, or when a cheaper or smarter one would clearly do better.\n"
                    "**Invocation Condition:** Call when the user asks you to change models, "
                    "names a specific model they want you to use, or asks you to go cheaper "
                    "or beefier for a task. Do not call it on your own for ordinary chat, "
                    "and do not call it twice in a row for the same model."
                ),
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "model": {
                            "type": "STRING",
                            "description": "Exact model id, as listed by listOpenCodeModels.",
                        },
                    },
                    "required": ["model"],
                },
            ),
            types.FunctionDeclaration(
                name="listOpenCodeModels",
                description=(
                    "List the models your replies can run on through the OpenCode gateway, "
                    "with the one you are using right now marked. Also lists the ones Gabriel "
                    "cannot use and why.\n"
                    "**Invocation Condition:** Call when someone asks which model you are "
                    "running on, asks what models are available, or asks what the cheapest, "
                    "fastest or best options are before asking you to switch."
                ),
                parameters={"type": "OBJECT", "properties": {}},
            ),
        ]

    async def handle(self, name, args):
        if name == "listOpenCodeModels":
            return await self._list()
        if name == "switchOpenCodeModel":
            return self._switch((args or {}).get("model", ""))
        return None

    def _get_llm(self):
        llm = patch.get_client()
        if llm is not None:
            return llm
        return getattr(self._session, "_llm", None)

    def _api_key(self) -> str:
        llm = self._get_llm()
        return (getattr(llm, "_api_key", "") or "") or str(self._cfg.get("api_key") or "")

    async def _list(self) -> dict:
        llm = self._get_llm()
        if llm is None:
            return {
                "error": "You are not running on the OpenCode gateway right now. Tell the "
                         "user you are on a different brain and cannot switch models from here."
            }
        base = getattr(llm, "_base_url", "") or oc.GO_CHAT_BASE
        active = getattr(llm, "_model", "") or ""
        ids = await asyncio.to_thread(
            oc.live_model_ids, base, self._api_key(), patch.STATE["session_id"], patch.STATE["user_agent"]
        )
        usable, unusable = [], []
        for model_id in (ids or sorted(oc.OPENCODE_GO_MODELS)):
            if not oc.chat_usable(model_id):
                unusable.append(f"{model_id} ({oc.unusable_reason(model_id)})")
                continue
            mark = " (you are using this)" if model_id == active else ""
            usable.append(f"{model_id}: {_tags(model_id)}{mark}")
        result = {
            "you_are_using": active,
            "models_you_can_switch_to": usable,
        }
        if unusable:
            result["cannot_be_used"] = unusable
        if not ids:
            result["note"] = "Could not reach the gateway for a live list, this is the known list."
        return result

    def _switch(self, model_id: str) -> dict:
        model_id = (model_id or "").strip()
        if not model_id:
            return {"ok": False, "error": "No model id given. Use listOpenCodeModels first."}
        llm = self._get_llm()
        if llm is None:
            return {
                "ok": False,
                "error": "You are not running on the OpenCode gateway right now, so there is "
                         "nothing to switch.",
            }
        if not oc.chat_usable(model_id):
            return {
                "ok": False,
                "error": f"'{model_id}' is one of the models OpenCode will not serve over plain "
                         f"chat, so Gabriel cannot talk to it. Pick one from listOpenCodeModels.",
            }
        if oc.model_info(model_id) is None:
            logger.info(f"switching to unknown model '{model_id}', no capability info for it")
        current = getattr(llm, "_model", "")
        llm._model = model_id
        logger.info(f"model switched from '{current}' to '{model_id}'")
        return {
            "ok": True,
            "model": model_id,
            "note": "Takes effect on your next reply. It stays until Gabriel restarts, the "
                    "config file is the permanent setting.",
        }
