"""Tools the AI can call to manage and look up voice fingerprints."""
import asyncio

from google.genai import types

from src.tools._base import BaseTool


class VoiceIDTools(BaseTool):
    tool_key = "voiceid"
    # set by the plugin entry before ToolHandler instantiates the class
    _recognizer = None

    def __init__(self, handler):
        super().__init__(handler)

    def declarations(self, config=None):
        return [
            types.FunctionDeclaration(
                name="saveVoice",
                description=(
                    "Remember the voice currently being spoken so you can identify them later. "
                    "Captures whatever speech is in your recent audio buffer (last few seconds), "
                    "turns it into a speaker fingerprint, and saves it under the given username.\n\n"
                    "**Invocation Condition:** Call this when someone tells you their name and "
                    "they are actively speaking, OR when you have visually identified who is "
                    "talking and want to remember their voice for next time. Call again with the "
                    "same name later to refine the fingerprint, the system averages multiple "
                    "captures. Do not call this without enough recent speech, the tool will "
                    "tell you if the buffer is too short."
                ),
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "username": {
                            "type": "STRING",
                            "description": "Name to save the voice under. Use the name the person actually goes by.",
                        },
                    },
                    "required": ["username"],
                },
            ),
            types.FunctionDeclaration(
                name="identifyCurrentSpeaker",
                description=(
                    "Figure out who is currently talking by comparing their voice against your "
                    "saved fingerprints. Returns the matched username and confidence, or "
                    "'unknown' with instructions to fall back on vision.\n\n"
                    "**Invocation Condition:** Call when you genuinely don't know who is "
                    "addressing you and it matters for the response. Do not call this every "
                    "single turn, only when speaker identity is actually unclear. If it returns "
                    "'unknown', look at the image/vision context provided to figure out who "
                    "is speaking, or ask their name."
                ),
                parameters={"type": "OBJECT", "properties": {}},
            ),
            types.FunctionDeclaration(
                name="listSavedVoices",
                description=(
                    "List every voice fingerprint you've saved, with how many samples each has. Voices saved with the "
                    "old voice model show a status, ones marked 'needs saveVoice again' wont be recognized until you re-save them.\n\n"
                    "**Invocation Condition:** Call when you want to know who you can recognize "
                    "by voice, or when the user asks who you remember."
                ),
                parameters={"type": "OBJECT", "properties": {}},
            ),
            types.FunctionDeclaration(
                name="forgetVoice",
                description=(
                    "Delete a saved voice fingerprint.\n\n"
                    "**Invocation Condition:** Call when the user asks you to forget someone's "
                    "voice, or when a saved fingerprint is clearly bad and you want a clean slate "
                    "to re-record."
                ),
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "username": {
                            "type": "STRING",
                            "description": "Name of the saved voice to delete.",
                        },
                    },
                    "required": ["username"],
                },
            ),
            types.FunctionDeclaration(
                name="renameVoice",
                description=(
                    "Rename a saved voice fingerprint, e.g. you saved someone as their VRChat "
                    "display name and now want to use their real name.\n\n"
                    "**Invocation Condition:** Call when the user explicitly asks to rename "
                    "one of your saved voices."
                ),
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "old_name": {"type": "STRING", "description": "Current name."},
                        "new_name": {"type": "STRING", "description": "New name."},
                    },
                    "required": ["old_name", "new_name"],
                },
            ),
        ]

    async def handle(self, name, args):
        rec = self._recognizer
        if rec is None:
            return {"error": "voiceid recognizer not initialized"}
        try:
            # embedding runs the model, keep it off the event loop
            if name == "saveVoice":
                return await asyncio.to_thread(rec.save_voice, str(args.get("username", "")))
            if name == "identifyCurrentSpeaker":
                return await asyncio.to_thread(rec.identify_current)
            if name == "listSavedVoices":
                voices = rec.list_voices()
                return {"voices": voices, "count": len(voices)}
            if name == "forgetVoice":
                return rec.forget_voice(str(args.get("username", "")))
            if name == "renameVoice":
                return rec.rename_voice(str(args.get("old_name", "")), str(args.get("new_name", "")))
        except Exception as e:
            return {"error": f"voiceid failed: {e}"}
        return None
