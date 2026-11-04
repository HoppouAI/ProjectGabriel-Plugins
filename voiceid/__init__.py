"""Voice fingerprinting plugin, the AI can save voices under names and ask who is talking."""
import logging

from src.plugins import Plugin, PluginContext

from .recognizer import VoiceRecognizer
from .tools import VoiceIDTools

logger = logging.getLogger(__name__)


class VoiceIDPlugin(Plugin):
    name = "voiceid"
    version = "0.4.0"
    api_version = 3
    description = "Voice fingerprinting via AntSpeaker MECT, AI can save voices to usernames and identify the current speaker"
    author = "HoppouAI"

    def setup(self, ctx: PluginContext):
        cfg = ctx.plugin_config
        threshold = float(cfg("similarity_threshold", 0.5))
        recognizer = VoiceRecognizer(
            data_dir=ctx.data_dir(),
            buffer_seconds=float(cfg("buffer_seconds", 6.0)),
            min_audio_seconds=float(cfg("min_audio_seconds", 1.5)),
            similarity_threshold=threshold,
            model=str(cfg("model", "mect_b2_vb2")),
            device=str(cfg("device", "auto")),
            keep_clips=bool(cfg("keep_clips", True)),
            max_clips=int(cfg("max_clips", 6)),
            migrate=bool(cfg("migrate_old_voices", True)),
            legacy_threshold=float(cfg("old_model_threshold", 0.8)),
        )
        self._recognizer = recognizer

        VoiceIDTools._recognizer = recognizer
        ctx.register_tool(VoiceIDTools)
        ctx.subscribe("mic_chunk", lambda data, sample_rate: recognizer.feed_audio(data, sample_rate))
        # first tick downloads and loads the model so the first tool call isnt the slow one
        ctx.register_periodic_task("upkeep", 6.0, recognizer.maintain, run_immediately=True)

        pending = len(recognizer.legacy.pending)
        ctx.logger.info(
            f"voiceid ready, {recognizer.voice_count()} saved voice(s)"
            + (f" ({pending} still on the old model)" if pending else "")
            + f", model={recognizer.encoder.name}, threshold={threshold}"
        )

    def teardown(self, ctx: PluginContext):
        try:
            if hasattr(self, "_recognizer"):
                self._recognizer._save()
        except Exception as e:
            ctx.logger.debug(f"voiceid teardown save errored: {e}")
