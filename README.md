# basalt-coder

This tool runs a local AI coding assistant: [OpenCode](https://opencode.ai), backed by a local model served by
[Basalt](https://github.com/jesdga95/basalt) - **Qwen3.8-Flash-Next**, **Qwen4-35B-A3B**, **Qwen3.8-27B** and
**DeepSeek-V4.1-Flash**, in Basalt's own `.basalt` pack format. OpenCode is optional: the Basalt server can run on
its own (`-NoOpencode`), whose local endpoint `http://127.0.0.1:<port>/v1` you can call as an OpenAI/Anthropic API.
Two **independent Isolation switches** put OpenCode, or the OpenCode-and-server pairing, behind a container wall
with no internet (see below). Everything installs per-user, so no admin rights are needed.

**The server runs in a container.** Basalt's engine needs the CUDA 13 runtime, which its release archives
deliberately do not carry, so basalt-coder builds a server image on the official `nvidia/cuda` runtime base with
the digest-verified Basalt release archive layered in (the same shape as Basalt's own Dockerfile, without the
from-source build). That means no host CUDA toolkit, no host Python environment, and no host engine files - just
Docker (Docker Desktop on Windows, with WSL2).

## Requirements

- Windows 10/11 x64 or Linux x64 with an **NVIDIA Blackwell GPU** (RTX 50-series or newer, compute capability
  12.0/12.1) and 8+ GB of VRAM, driver R580 or newer.
- **Docker** (Docker Desktop with the WSL2 backend on Windows) - the Basalt server runs inside it with GPU
  passthrough.
- Python 3.9+ for the tool itself.
- Enough system RAM for the model you pick (see the table below; Basalt keeps the experts that do not fit in
  VRAM in system RAM, and reads the rest from the SSD).

## Install (once)

1. Install Python 3.9+ if you don't have it, then clone this repo to a permanent location, e.g.:

   ```
   git clone --recurse-submodules https://github.com/ggilman/basalt_coder.git D:\tools\basalt_coder
   ```

   (The shared engine code lives in the `localcode_lib` submodule.)

2. Run the setup once:

   ```
   python D:\tools\basalt_coder\basalt-coder.py -Setup
   ```

   It checks the PC (Blackwell GPU, Docker, disk space), then asks the setup questions - model variant, model
   folder, context, KV cache, port, isolation, whether to start OpenCode, and whether to add the `bcode`
   shortcut. The answers are saved and the install runs: the Basalt server image is built (first time takes a
   few minutes), the model pack is downloaded, and OpenCode and ripgrep are installed if you want them.

## Daily use

Open a terminal, change to the project folder you want OpenCode to work on, and run:

```
cd D:\path\to\my-project
bcode
```

`bcode` starts the server if needed, waits for the model to load (a large pack takes several minutes), and opens
OpenCode in the current folder; when you quit OpenCode the server stops and RAM/VRAM are freed. If **Start OpenCode**
is unchecked in the setup menu, `bcode` instead ends with a
small window holding the server — the window names the endpoint (`http://127.0.0.1:<port>/v1`, callable as an
OpenAI/Anthropic API) and Close stops the server.

If you skipped the shortcut, run the full path instead (`python D:\...\basalt_coder\basalt-coder.py`), or add
the shortcut later with `basalt-coder -Alias`.

| Command | What it does |
|---|---|
| `basalt-coder` | Sets up whatever is missing, starts the server, and opens OpenCode in the current folder |
| `basalt-coder -CheckOnly` | Shows the specs, the chosen model, disk space, and what is installed. Changes nothing |
| `basalt-coder -NoLaunch` | Sets up and starts the server only |
| `basalt-coder -NoOpencode` | Server-only runs: no OpenCode check or install; the run ends with a hold window instead |
| `basalt-coder -Stop` | Stops the Basalt server container |
| `basalt-coder -Status` | Opens the speed dashboard window (state, speed, context, GPU/VRAM/RAM bars) in the background; the command finishes, close the window to quit |
| `basalt-coder -RotateApiKey` | Generates a fresh API key for the local server right away (the first run rotates every 90 days) |
| `basalt-coder -Update` | Moves basalt-coder itself to its newest release |
| `basalt-coder -Setup` | The setup menu, then installs and configures everything and stops |
| `basalt-coder -NoGui` | Force the console interface instead of the GUI window (setup menu, `-Status` panel) |
| `basalt-coder -DataDir E:\models` | Puts the model files somewhere specific |
| `basalt-coder -Family qwen4 -Model NVFP4` | Overrides the automatic model choice |
| `basalt-coder -Context 65536` / `-Port 8082` | Sets the context size and server port (default 8082 on this build) |
| `basalt-coder -Kv int8` | Sets the KV cache quant (choices are per model; Basalt's defaults apply otherwise) |
| `basalt-coder -Isolation docker` | Keeps OpenCode away from the internet (`none` / `local` / `docker` / `podman` / `wsl`) |
| `basalt-coder -EngineIsolation docker` | Puts OpenCode and the server on an internal network; nothing is published on the host |
| `basalt-coder -Alias` | Adds the permanent `bcode` alias to the calling shell |
| `basalt-coder -Help` | Shows all options |

## The models

Basalt serves one `.basalt` pack per model, downloaded from Hugging Face into the model folder
(default `%USERPROFILE%\ai-models\models`). The setup menu grades each variant against this PC's RAM and card
and pre-selects the best one it can run.

| Variant | Pack size | Notes |
|---|---|---|
| Qwen3.8-Flash-Next NVFP4-DQ6_K | ~123 GB | Basalt's headline model; 262K context (YaRN beyond); the experts Basalt's `resident-experts` keeps in RAM |
| Qwen4-35B-A3B NVFP4 | ~32 GB | The compact coding model; 1M context; built for 16 GB cards (RAM tier holds what the card cannot) |
| Qwen4-35B-A3B MXFP8 | ~58 GB | The 8-bit pack, closer to BF16; one card only |
| Qwen3.8-27B QUASAR-NVFP4 | ~20 GB | Dense 27B; 262K context; ~16 GB card with the drafter |
| DeepSeek-V4.1-Flash UD-IQ1_M | ~242 GB | The giant; 1M context; needs 121+ GB of system RAM to run well |

KV cache choices are per model and default to Basalt's standard settings (fp16 for the Qwen models, fp8 for
DeepSeek); `int8` halves the Qwen KV memory and is the usual choice for long contexts.

## Security

- The server API key is generated on first run, stored owner-only in `%LOCALAPPDATA%\basalt-coder\api_key`,
  sent as a Bearer key, and rotated every 90 days (`-RotateApiKey` rotates immediately). The key reaches the
  container through a read-only file mount and `--api-key-file`; it is never in the image or the config.
- Release archives are downloaded with the sha256 digest GitHub publishes for each asset and verified before
  use. Model packs are verified against the exact byte count from the Hugging Face API and fingerprinted
  (size + mtime) in `%LOCALAPPDATA%\basalt-coder\model_integrity.json`.
- The server container publishes its port on `127.0.0.1` only; with `-EngineIsolation docker` nothing is
  published at all and OpenCode reaches it by name on an internal network.
- OpenCode runs with sharing, autoupdate and cloud providers disabled.

## Project layout

| File | Role |
|---|---|
| `basalt-coder.py` | entry: `main()`, `parse_args()`, the run phases |
| `bc_data.py` | the model table, KV/context data, Basalt defaults |
| `bc_engine.py` | `BasaltAdapter`: image install, pack download, config, server lifecycle, gates |
| `setup.py` | setup menu text and option builders |
| `status.py` | the status dashboard |
| `localcode_lib/` | the shared library (git submodule): console, downloads, probing, prompts, alias install, server/key management |

`localcode_lib` is engine-agnostic code shared with the sibling projects; the engine-specific half is exactly
`bc_data.py` + `bc_engine.py` behind the `EngineAdapter` protocol.

## License

MIT
