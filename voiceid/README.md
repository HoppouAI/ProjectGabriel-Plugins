# voiceid plugin

Voice fingerprinting for ProjectGabriel. Gabriel can remember people by their voice and recognize them
later, even when he can't see who is talking. Built on [AntSpeaker](https://github.com/ant-research/AntSpeaker)
MECT, a small speaker verification model from Ant Group.

## What it does

- Listens to the mic stream Gabriel already gets and keeps the last few seconds in memory.
- When Gabriel asks who is talking, it takes the newest thing someone said (it stops at the last pause,
  so two people talking one after the other don't get mixed together) and turns it into a voice
  fingerprint.
- Compares that fingerprint with everyone he has saved. A close enough match gives him a name, otherwise
  he is told to look at the image or just ask.
- Before saving a voice it checks that the clip is really one person. If it sounds like two people, he is
  asked to wait until only that person is talking.

## Tools Gabriel can call

- `saveVoice(username)`: remember whoever is talking right now under that name. Calling it again for the
  same name adds another sample and makes recognition steadier.
- `identifyCurrentSpeaker()`: who is talking, with a confidence, or `unknown` plus a hint to use vision.
- `listSavedVoices()`: everyone he can recognize. People still on an older voice model show a status.
- `forgetVoice(username)`: delete a saved voice and its clips.
- `renameVoice(old_name, new_name)`: rename a saved voice.

## Install

Needs `torch` and `numpy`, which a normal Gabriel install already has. Nothing else to install.

The model itself is not in this repo. **The first time the plugin starts it downloads it** from
Hugging Face (about 46 MB) into `data/plugins/voiceid/model/`. The download is pinned to a fixed version
and checked against its known checksum, so a changed or broken file is thrown away instead of used. After
that it loads in a second or two. It runs on your graphics card when there is one (about 80 ms per
check) and on the CPU otherwise (about 1 second per check).

## Upgrading from the old Resemblyzer version

Old saved voices are kept and move over to the new model on their own.

The old version only stored a fingerprint for each person, not their audio, and a fingerprint from one
model can't be converted into another. So on first start the plugin keeps your old voices to the side,
and while Resemblyzer is still installed it listens in the background: when someone talks and the old
fingerprint clearly recognizes them, that same audio is fingerprinted with the new model under their
name. After a few times they are fully moved over. Calling `saveVoice` for someone also moves them over
right away.

- Your old files are not deleted, they are moved to `data/plugins/voiceid/old_stores/`.
- Leave `resemblyzer` installed until `listSavedVoices` shows nobody still on the old model, then you
  can remove it.
- If Resemblyzer is not installed, or voices came from the old SpeechBrain test branch, those people are
  listed as needing `saveVoice` again. Gabriel is told about this when he can't recognize someone.

From now on the plugin also keeps a few short clips of each saved voice. If the model ever changes again
(for example if you switch to a different checkpoint in the config), everyone is re-fingerprinted from
those clips automatically and nobody has to be saved again.

## Config (optional)

Open Gabriel's `config/gabriel.yml`, find the `plugins:` section (add it if it is not there) and add a `voiceid:` block. Every setting is optional. If you set an api key for it, put that in `config/secrets.yml` under the same `plugins:` and `voiceid:` lines instead:

```yaml
plugins:
  voiceid:
    similarity_threshold: 0.5    # how close a voice has to be to count as a match
    min_audio_seconds: 1.5       # how much recent audio is needed before it tries
    buffer_seconds: 6.0          # how much recent audio is kept in memory
    device: auto                 # auto, cuda or cpu
    model: mect_b2_vb2           # mect_b2_vb2 (best), mect_b2_vc2, or mect_a1_vc2 (smaller, 19 MB)
    keep_clips: true             # keep short voice clips so a model change can redo everyone
    max_clips: 6                 # clips kept per person, newest win
    migrate_old_voices: true     # move old Resemblyzer voices over as people talk
    old_model_threshold: 0.8     # how sure the old model has to be before it moves someone
```

Raise `similarity_threshold` if Gabriel mixes people up, lower it if he keeps saying `unknown` for people
he should know. In testing with generated voices the same person scored 0.6 and up and different people
stayed under 0.44, real VRChat audio may need a small nudge either way.

## Privacy

Voice fingerprints, and (unless you turn off `keep_clips`) a few short clips per saved person, are stored
in `data/plugins/voiceid/` on your own machine. Nothing is uploaded anywhere. `forgetVoice` deletes both.
Muting Gabriel's mic also stops audio from reaching this plugin.

## License

- **Model weights:** the AntSpeaker checkpoints are released under
  [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) by Ant Group. That means
  **non-commercial use only**: you can use this plugin for your own Gabriel, but not as part of anything
  you sell or run for money. The weights are downloaded from
  [AntResearch/AntSpeaker](https://huggingface.co/AntResearch/AntSpeaker) and are not part of this repo.
- **Model code:** the files in `antspeaker/` are copied from the
  [AntSpeaker repo](https://github.com/ant-research/AntSpeaker) and carry Apache 2.0 headers (full text in
  `antspeaker/LICENSE-APACHE-2.0.txt`). The only changes are import fixes, noted at the top of each changed
  file. The upstream repo also ships a CC BY-NC-SA 4.0 license file, included as
  `antspeaker/LICENSE-repo.txt`.
- **Plugin code:** everything else is under the same license as ProjectGabriel (AGPL 3.0).

Paper: Zheng et al., "MECT: Mixture of Experts with CNN-Transformer Network for Speaker verification",
2026, [arXiv:2609.24061](https://arxiv.org/abs/2609.24061).
