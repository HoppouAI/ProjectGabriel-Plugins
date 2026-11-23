<div align="center">

# OpenCode Go for Project Gabriel

Runs Gabriel's **local backend** brain on an [OpenCode](https://opencode.ai) Go or Zen
subscription instead of a model on your own machine. One API key, 30+ models,
no GPU at home.

[![Plugin api v4](https://img.shields.io/badge/api__version-4-2ea44f)](#)
[![Backend](https://img.shields.io/badge/backend-local-orange)](#)
[![Models](https://img.shields.io/badge/models-30%2B-9333ea)](https://opencode.ai/docs/go/)
[![No GPU](https://img.shields.io/badge/gpu-not%20needed-success)](#)

</div>

---

## Why this exists

The local backend already speaks plain OpenAI chat completions, which is what
OpenCode serves, so in theory you could just change one URL. In practice the
gateway has a handful of rules that a plain HTTP client walks straight into:

1. **The routing session.** Since 2026/09/05 the gateway answers
   `400 MissingSessionID` to any request that does not carry an
   `x-opencode-session` header. It wants a stable id per conversation, so it can
   pin one conversation to one backend and keep the prompt cache warm. A plain
   HTTP client sends nothing, and the local backend has no way to add it.
2. **The reasoning param.** The local backend's config takes `reasoning_effort:
   off`. The gateway does not know `off`, it wants `none`, and eight of the
   models are thinking-only and reject being switched off at all.
3. **The thinking field.** Most models stream their thinking as
   `reasoning_content`, but Kimi, Hy3, MiMo, MiniMax M2.5 and Step stream it as
   `reasoning` instead. The local backend only reads the first name, so on those
   models the thinking is invisible (and the model looks like it went quiet).
4. **DeepSeek's thinking replay.** DeepSeek on this gateway thinks by default
   and the upstream wants the thinking text back on every assistant turn. Gabriel
   sends assistant turns without it, which is fine while every turn is fresh but
   breaks as soon as the same turn is resubmitted.

This plugin covers all four, plus the smaller paper cuts (one model rejects
`temperature` outright, gateway error bodies that say nothing useful), and adds
two tools so Gabriel can list and switch models.

> [!NOTE]
> This is for `backend: local`. The cloud backend is Gemini Live, which is a
> different animal entirely and has nothing to do with OpenCode.

---

## Table of contents

1. [Install](#install)
2. [Point Gabriel at the gateway](#point-gabriel-at-the-gateway)
3. [Picking a model](#picking-a-model)
4. [What the plugin actually does](#what-the-plugin-actually-does)
5. [Tools](#tools)
6. [Config reference](#config-reference)
7. [Troubleshooting](#troubleshooting)
8. [Notes and limits](#notes-and-limits)

---

## Install

Grab an API key first. Sign in at [opencode.ai/console](https://opencode.ai/console),
subscribe to Go (Go Plus if you want the higher caps), then create the key and
copy it. The key is a normal bearer token, the same one the OpenCode app uses.

Then, from your Gabriel install root, with this repo cloned next to it:

```powershell
Copy-Item -Recurse -Force ..\ProjectGabriel-Plugins\opencode_go plugins\
```

Nothing to pip install, the plugin only uses what the host already has. If you
use the bundled `plugins.bat` helper instead, it does the copy for you.

---

## Point Gabriel at the gateway

Three of Gabriel's config files need a line or two. In `config/gabriel.yml`,
the `backend:` line needs to say `local`:

```yaml
backend: local
```

In `config/local.yml`, the `local:` section, then `llm:` inside it, needs the
gateway as its server:

```yaml
local:
  llm:
    base_url: "https://opencode.ai/inference/go/openai/v1"
    model: "deepseek-v4.1-flash"
    temperature: 0.8
    top_p: 0.95
    max_tokens: 1024
    reasoning_effort: ""
    dynamic_tools: true
```

And your OpenCode key goes in `config/secrets.yml`, under the same `local:`
and `llm:` lines:

```yaml
local:
  llm:
    api_key: "<your OpenCode API key>"
```

Notes on those lines:

- `base_url` is the Go endpoint for plain chat completions. Zen
  (`https://opencode.ai/inference/openai/v1`) works the same way if you are
  paying per request instead of subscribing, but see the limits section before
  you count on Zen's free models.
- `model` has to be one the gateway serves over plain chat completions. See
  [picking a model](#picking-a-model).
- `api_key` is your OpenCode key. It is not a secret from OpenCode's point of
  view, it is just how the gateway knows it is you.
- `reasoning_effort` is safest left empty. If you do set it, use one of `none`,
  `minimal`, `low`, `medium`, `high`, `xhigh` or `max`. The plugin quietly
  translates `off` into `none` for you, and drops it entirely on models that
  will not accept it.
- `dynamic_tools: true` is worth turning on here. The local backend otherwise
  sends every one of Gabriel's ~100 tool schemas on every turn, which is a lot
  of input tokens when you are paying per token.

The local backend also wants an external TTS provider (breeze_tts, omnivoice,
pocket_tts, one of the built in cloud voices), same as it always does. That has
nothing to do with this plugin, it is just how `backend: local` works.

---

## Picking a model

Of the 37 models a Go key can see, 28 work over plain chat completions and 9 do
not. The plugin knows which is which and will tell you, both at startup and
through the model list tool.

Prices are per million tokens, from the OpenCode Go docs. "Always thinks" means
the model is thinking-only on this gateway: it works fine, but you cannot turn
its thinking off.

**Good picks**

| Model | In / Out | Why you'd pick it |
| :-- | :-- | :-- |
| `deepseek-v4.1-flash` | $0.15 / $0.60 | The default. Cheap, sees screenshots, 1M context, strong tool calls, thinking optional. |
| `mimo-v2.6-flash` | $0.14 / $0.28 | Cheapest per output token that still sees screenshots. |
| `glm-5.3-flash` | $0.15 / $0.50 | Fast, sees screenshots, very good instruction following. Always thinks, so it is a little slower to start. |
| `hy3` | $0.14 / $0.58 | Cheap, text only, fast. |
| `minimax-m3` | $0.30 / $1.20 | Cheap, 1M context, no vision, good at long tool chains. |
| `longcat-2.0` | $0.30 / $1.20 | Cheap, 1M context, no vision. |
| `deepseek-v4-pro` | $0.66 / $1.98 | When flash is not smart enough. |
| `kimi-k2.7-code` | $0.95 / $4.00 | Better at code and long agentic loops. Always thinks. |
| `kimi-k3` | $3.00 / $15.00 | The expensive tier, if you want it. |
| `glm-5.3` | $1.40 / $4.40 | Mid tier, always thinks, no vision. |

**Free right now**, and free ones still count against nothing on a Go plan:
`longcat-2.5-preview-free` (sees screenshots) and `beam-free` (always thinks).

**Cannot be used.** OpenCode only serves these over the Responses, Anthropic or
Google protocols, which this plugin does not speak. Ask for one and the gateway
answers `Model does not support this protocol`, which the plugin turns into a
plain sentence:

`claude-haiku-5-5`, `gemini-4-argon-contributor`, `gpt-5.6-luna`, `gpt-6-luna`,
`grok-4.6`, `grok-4.7`, `minimax-m2.7`, `muse-spark-1.2-contributor`,
`muse-spark-1.3-contributor`

Models the plugin does not know about are passed through untouched. If OpenCode
adds something new, it will just work.

---

## What the plugin actually does

Everything happens inside the one LLM client the local backend builds, so there
is no second process, no proxy, no server to babysit.

**It sends the routing session id.** One id per Gabriel install, generated on
first run and remembered in `data/plugins/opencode_go/session.json`, so the
gateway keeps routing you to the same backend across restarts and the prompt
cache stays warm. Set `session_id` in the plugin config if you would rather pin
your own value. It is the honest reading of what the gateway asks for: one
conversation, one id.

**It also sends a user agent and `x-opencode-client`.** The docs ask third party
clients to identify themselves rather than look like a generic SDK.

**It normalises the thinking field.** Kimi, Hy3, MiMo, MiniMax M2.5 and Step
stream thinking as `reasoning`; the host only reads `reasoning_content`. The
plugin rewrites the stream on the way in, so thinking shows up (and the "is he
thinking" chatbox line appears) on those models too. It is careful to leave
`reasoning_details`, which is a different field, alone.

**It replays DeepSeek thinking.** The plugin watches the thinking stream and
hands it back on the assistant turn that follows, which is what the official AI
SDK clients do. Turns from before the plugin loaded, or from a different model,
get an empty string instead. Models outside the DeepSeek family never see the
field at all. There is a setting to force this on or off.

**It fixes `reasoning_effort`.** `off` becomes `none`, and on the eight
thinking-only models the value is dropped entirely rather than letting the
gateway 400 the whole turn.

**It drops params the picked model rejects.** `kimi-k2.7-code` is the one model
that refuses `temperature` outright, so the plugin drops `temperature` and
`top_p` for it.

**It translates gateway errors.** `api_key_expired`, `MissingSessionID`,
`FreeTierError`, `model_coming_soon`, protocol errors and unknown model ids all
become one short line that says what to do about it, which matters because those
lines land in the VRChat chatbox and are capped at ~144 characters.

---

## Tools

Two tools, both under `plugin_tools.opencode_go` in `tools.yml` like always.

| Tool | What it does |
| :-- | :-- |
| `listOpenCodeModels` | Lists what your key can actually run right now (it asks the gateway), tags each one, and marks the model Gabriel is on. Also lists what cannot be used and why. |
| `switchOpenCodeModel` | Makes Gabriel switch his own brain to another model mid session. Takes effect on the next reply, lasts until restart. Refuses models with an incompatible protocol and tells him why. |

The config file is still the source of truth. A switch is a session level thing,
it is not written back to `config/local.yml`.

---

## Config reference

Optional block, goes in `config/gabriel.yml` under the `plugins:` section,
next to your other plugin settings. If you set `api_key` here, put that one
line in `config/secrets.yml` under the same `plugins:` and `opencode_go:` lines instead. Every key has a sane default, an empty block
behaves the same as no block.

```yaml
plugins:
  opencode_go:
    session_id: ""                  # blank = generated once and remembered
    user_agent: "project-gabriel/1.0"
    api_key: ""                     # only to override the key from local, then llm
    reasoning_replay: "auto"        # auto | always | never
    strip_unsupported_params: true
    normalize_reasoning_field: true
```

| Key | Default | What it does |
| :-- | :-- | :-- |
| `session_id` | generated | Routing id sent as `x-opencode-session`. Blank means generate one and store it in the plugin's data folder. |
| `user_agent` | `project-gabriel/1.0` | User agent sent to the gateway. |
| `api_key` | empty | The plugin normally uses whatever is in the `api_key` line under `local:`, `llm:`. Set this only if you would rather keep the key here. |
| `reasoning_replay` | `auto` | `auto` replays thinking for the DeepSeek family. `always` forces it for any model, `never` turns it off. |
| `strip_unsupported_params` | `true` | Fixes `reasoning_effort` and drops `temperature` and `top_p` when the picked model rejects them. |
| `normalize_reasoning_field` | `true` | Rewrites `reasoning` to `reasoning_content` in the stream so the host can see thinking on Kimi, Hy3, MiMo, MiniMax M2.5 and Step. |

There is also a `config.example.yml` in this folder with the same keys and the
matching `local:` block, for copy pasting.

---

## Troubleshooting

**"your OpenCode key has expired"**
OpenCode keys expire and signing in again does not renew them. Open the console,
create a new key, paste it into the `api_key` line under `local:`, then `llm:` in
`config/secrets.yml`.

**"free tier only works inside the OpenCode app"**
Zen's free models are gated on the client. They answer a 403 with that message
for anything that is not the OpenCode app itself, no matter how valid your key
is. Use a Go plan, or one of the free-with-Go models listed above, which are not
gated that way.

**"OpenCode refused the request because the routing session header was missing"**
The patch did not attach. It happens if something else replaced the LLM client,
or if you reloaded plugins without restarting. Restart Gabriel. This one is
worth reporting if it keeps happening, the plugin is supposed to make it
impossible.

**"that model does not speak the plain chat protocol"**
You picked one of the nine blocked models from the list above. Pick a chat model.

**"OpenCode does not have that model"**
Typo, or a model id that has been retired. Ask Gabriel to list models.

**"OpenCode has that model switched off on their side right now"**
That is `model_coming_soon`, a routing state on their end, not your account. Try
again later or switch models. It runs in windows, minutes to hours.

**Gabriel goes quiet and never says anything**
This used to happen on Kimi, Hy3 and MiMo because their thinking ran without the
final answer fitting in the budget. The plugin surfaces the thinking now, so
turn `max_tokens` up if a model spends its whole allowance thinking. The host
also forces a second, tool-free pass when a turn produces no speech, which
usually rescues it.

**Gabriel's replies are slow to start**
Long prompts with lots of tools plus a thinking-only model is just tokens. Turn
`dynamic_tools` on, keep `history_messages` around 30, and prefer
`deepseek-v4.1-flash` or `mimo-v2.6-flash` if you want the snappiest ones.

**Everything works but nothing changed**
The plugin is only active when the local backend is pointed at an
`opencode.ai` URL. It says so at startup in the log
(`local backend brain: ... via ...`), and stays quiet otherwise.

---

## Notes and limits

- **Local backend only.** With `backend: gemini_live` the plugin registers its
  tools and otherwise does nothing.
- **Chat completions only.** Models OpenCode serves over the Responses,
  Anthropic or Google protocols are not reachable until someone writes those
  adapters.
- **One conversation, one session id.** Gabriel's local backend is a single
  rolling conversation, so one id is right for it. Rotate it by deleting the
  file in the plugin's data folder if you ever want a cold start.
- **A switch does not persist.** `switchOpenCodeModel` changes the running
  session, `config/local.yml` is what survives a restart.
- **Thinking-only models cannot be hurried.** Eight of them will not take
  `reasoning_effort: none`, and some will not take `low` either. If you want
  fast first words, pick a model whose thinking you can switch off, like
  DeepSeek V4.1 Flash or MiMo V2.6 Flash.
- **Vision needs two switches.** Gabriel only sends screenshots when the local
  backend's vision setting is on, and the model has to see images. DeepSeek V4.1
  Flash, GLM 5.3 Flash, MiMo V2.5/V2.6 and the free LongCat preview all do.
- **Costs are real.** Go plans have per model monthly caps ($15 to $80 of
  included usage per model), and going over means falling back to your balance
  if you enabled that. Leaving `reasoning_effort` empty keeps thinking at the
  model's default, which is usually the cheapest sane setting.
- **The model table is a snapshot.** It was filled in by probing the gateway on
  2026/10/18. Model ids OpenCode adds later still work, they just run without
  the parameter trimming until the table is refreshed.
- **This talks to OpenCode's gateway the way their docs ask third party clients
  to.** If they change the contract again, the fix lives in `client.py` and
  `patch.py`, and the failure will show up as a translated error line rather
  than a mystery 400.

