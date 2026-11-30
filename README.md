# ollama-local

Ollama on the Intel Arc A770 (16 GB) using the stock `ollama/ollama` image and its
Vulkan backend. API at `http://localhost:11434`, and on the LAN at `http://192.168.252.20:11434`.

## Quick start

```bash
cp .env.example .env       # then adjust
./manage.sh start
./manage.sh provision      # pulls everything in models.txt
./manage.sh status         # confirms the A770 is the inference device
```

## Commands

```bash
./manage.sh start | stop | restart | status | logs | shell
./manage.sh update             # after bumping OLLAMA_VERSION in .env
./manage.sh provision          # pull models.txt
./manage.sh chat qwen3:8b
./manage.sh ollama list        # any ollama CLI command: pull, rm, ps, show ...
./manage.sh bench --label <name> --out benchmarks/$(date +%F).jsonl
```

## Consumers

| Consumer | Endpoint(s) | Model | Notes |
|---|---|---|---|
| Silo (AI provider, type `ollama`) | `/v1/chat/completions`, `/v1/embeddings`, `/api/tags` | qwen3:8b (chat); embedding model TBD | Base URL `http://192.168.252.20:11434`. Set `ai.reasoning_effort` to `none` for qwen3 models |
| ha_boss | `/api/generate` | llama3.1:8b | |
| opn_boss | `/api/generate` | phi3:mini (code default) / llama3.2:3b (config, not installed) | |

## Thinking models (qwen3, qwen3.5)

They reason before answering by default: about 250 to 400 extra tokens, around 10 s per
call. The only way to turn that off is per request:

- native API: `"think": false`
- OpenAI-compatible API: `"reasoning_effort": "none"`

Modelfile approaches don't work. `PARAMETER think false` is rejected and
`SYSTEM /no_think` is ignored (verified on 0.40.19, see BENCHMARKS.md).

## Configuration

All settings are in `.env` (template: `.env.example`). Ollama settings that matter:

| Variable | Value | Why |
|---|---|---|
| `OLLAMA_FLASH_ATTENTION` | `true` (fixed in compose) | Required for the quantized KV cache; models fail to load without it |
| `OLLAMA_KV_CACHE_TYPE` | `q8_0` | Halves KV memory, so 8–9B models fit fully on GPU at 32k |
| `OLLAMA_CONTEXT_LENGTH` | `32768` | Per slot. KV memory scales with context × parallel |
| `OLLAMA_NUM_PARALLEL` | `2` | |
| `OLLAMA_MAX_LOADED_MODELS` | `3` | Only one 8B model fits at 32k × 2 (~9–10 GB each); others are evicted (~2–3 s reload) |

Only the Arc (`card1`/`renderD129`) is passed into the container. The iGPU
(`card0`/`renderD128`) is Silo's transcoder.

## Upgrading

1. Set `OLLAMA_VERSION` in `.env` to the new `ollama/ollama` tag.
2. Run `./manage.sh update`, then `./manage.sh bench …` and compare against BENCHMARKS.md.
   This runs a load test that briefly unloads models, so consumers see a few seconds of reload.

Rollback: set the old tag and run `./manage.sh update`. The model store is shared and compatible.

## Troubleshooting

- **Slow (~8 tok/s) or high CPU:** check `./manage.sh ollama ps`. If PROCESSOR shows a CPU share,
  the model plus its KV cache doesn't fit. Lower the context or parallel, or unload other models.
- **`./manage.sh status` shows no GPU line:** check `ls -l /dev/dri/by-path` and the device paths in `.env`.
- **Model fails to load with "quantized V cache requires flash_attn":** flash attention has been turned off.
