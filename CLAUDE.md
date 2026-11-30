# CLAUDE.md

Ollama on the Intel Arc A770 via the stock `ollama/ollama` image (Vulkan backend). Operations,
consumers and configuration are in README.md; measured performance is in BENCHMARKS.md.

## Facts that aren't obvious from the files

- **Backend choice is measured.** Vulkan 0.40.19 beat the old eleiton SYCL 0.18 image (~1.8×) and
  eleiton SYCL 0.40.19 on generation for 8–9B models (phi3:mini is the exception, 12% slower). SYCL is
  ~1.6× faster at prompt eval. Re-run
  `./manage.sh bench` and append to BENCHMARKS.md before changing backend or version.
- **`OLLAMA_FLASH_ATTENTION=true` is load-bearing.** With `OLLAMA_KV_CACHE_TYPE=q8_0`, every model
  fails to load without it. On the old 0.18 image the q8_0 setting was silently ignored, which is
  why models used to spill to CPU.
- **qwen3/qwen3.5 thinking can only be disabled per request** (`think: false`, or
  `reasoning_effort: "none"` on /v1). Don't add Modelfiles for it: `PARAMETER think false` is
  rejected and `SYSTEM /no_think` does nothing.
- **Consumers:** Silo (`~/Projects/silo/deploy`) uses this as its `ollama` AI provider over the LAN
  (`http://192.168.252.20:11434`, OpenAI-compatible routes). opn_boss calls `/api/generate` on
  localhost. ha_boss no longer uses an LLM. Changing the port, binding or model names affects them.
- **GPU sharing:** only card1/renderD129 (Arc) is passed in. renderD128 (UHD 770) is Silo's QSV
  transcoder; don't pass all of /dev/dri.
- **Model store** is `MODELS_PATH=/gow/ai/ollama` (NVMe), shared across Ollama versions.
- **Only one model stays in VRAM** at 32k × 2 slots: 8B models take ~9–10 GB, and phi3:mini ~17 GB
  (no GQA, so it spills to CPU even alone). Consumers on different models evict each other, at
  ~2–3 s per reload.
- `./data/` holds about 12 GB from the IPEX/OpenVINO/WebUI era. Nothing reads it; compose requires
  `MODELS_PATH` to be set, so it can't fall back to it.
