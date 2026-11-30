# Ollama Benchmark Tracking

Intel Arc A770 (16GB VRAM). Entries before 2026-11-30 used IPEX-LLM; from then on, stock Ollama + Vulkan.

## How to Reproduce

```bash
# Ensure services are running
./manage.sh status

# Run the benchmark script
./manage.sh bench --label <name> --out benchmarks/$(date +%F).jsonl
```

Throughput comes from Ollama's timing fields (`eval_count`/`eval_duration` for generation, `prompt_eval_count`/`prompt_eval_duration` for prompt processing). `wall_s` (client wall clock) and `load_duration` are recorded too. Raw results go in `benchmarks/<date>.jsonl`.

**Cold run** = model unloaded first (`keep_alive: 0`), measures load + inference.
**Warm run** = model already resident in VRAM.

---

## Results

### 2026-03-03 — Baseline

**Stack:** `intelanalytics/ipex-llm-inference-cpp-xpu:latest` · Ollama v0.9.3 · IPEX-LLM oneAPI
**Config:** 37/37 layers on GPU · SYCL0 · 2048 ctx (Ollama default) · Q4_K_M quant
**Prompt:** ~23-word instruction ("explain transformers in ML…"), output uncapped for 3b, capped at 400 tok for 8b

| Model | Params | Quant | VRAM | Cold tok/s | Warm tok/s | Prompt eval (warm) |
|-------|--------|-------|------|-----------|-----------|-------------------|
| `llama3.2:3b` | 3.2B | Q4_K_M | ~2.0 GB | 54.0 | **53.9** | ~3000 tok/s |
| `deepseek-r1:8b` | 8.2B | Q4_K_M | ~4.6 GB | 35.4 | **35.3** | ~670 tok/s |

Notes:
- Cold≈warm for generation speed — model load overhead is minimal once GPU is initialized
- Prompt eval speed difference (3000 vs 670) is expected: smaller model fits more of the KV cache in fast VRAM
- `llama3.1:8b` and `phi3:mini` (production models) not yet pulled; expected ~35 tok/s and ~50+ tok/s respectively
- Model storage: ZFS (`tank/home`, spinning-rust NAS equivalent)

---

### 2026-03-03 — Move model storage to NVMe (`/gow`)

**Stack:** `intelanalytics/ipex-llm-inference-cpp-xpu:latest` · Ollama v0.9.3 · IPEX-LLM oneAPI
**Config:** 37/37 layers on GPU · SYCL0 · 2048 ctx · Q4_K_M quant
**Change:** Models moved from `./data/models` (ZFS `tank/home`) → `/gow/ai/ollama` (NVMe f2fs/zstd, `/dev/nvme0n1p1`)
**Prompt:** same as baseline

| Model | Params | Quant | VRAM | Cold tok/s | Warm tok/s | Prompt eval (warm) |
|-------|--------|-------|------|-----------|-----------|-------------------|
| `llama3.2:3b` | 3.2B | Q4_K_M | ~2.0 GB | 52.3 | **53.7** | ~3000 tok/s |
| `deepseek-r1:8b` | 8.2B | Q4_K_M | ~4.6 GB | 35.4 | **35.3** | ~660 tok/s |

**Comparison vs ZFS baseline:**

| Model | ZFS warm | NVMe warm | Delta |
|-------|---------|----------|-------|
| `llama3.2:3b` | 53.9 | 53.7 | −0.4% (noise) |
| `deepseek-r1:8b` | 35.3 | 35.3 | 0.0% |

Notes:
- **No measurable difference** — generation speed is GPU-bound, not storage-bound. Once the model is loaded into VRAM, the storage device is irrelevant to inference throughput.
- Cold load time slightly slower for 3b (30.4s vs 21.7s total duration) but this includes GPU init and is not purely I/O
- NVMe is still the right choice for faster initial model load and future larger models that don't fully fit in VRAM (requiring streaming from disk mid-inference)

---

### 2026-11-30 — Backend shoot-out: current SYCL 0.18 vs eleiton SYCL 0.40.19 vs stock Vulkan 0.40.19

**Harness:** `scripts/bench.py` (raw JSONL: `benchmarks/2026-11-30.jsonl`). Ollama timing fields; temp 0, seed 42, 256 generated tokens, 3 warm runs (generation spread < 1.5% except A0 llama3.1 at 7%; prompt eval is noisier, e.g. B1 843–1476 tok/s).
**Common config:** A770 only (card1/renderD129) · `OLLAMA_CONTEXT_LENGTH=32768` · `NUM_PARALLEL=2` (so 64k KV per model) · `KV_CACHE_TYPE=q8_0` · models from `/gow/ai/ollama`

| Variant | Image | FA | llama3.1:8b | qwen3:8b-nothink¹ | phi3:mini | qwen3.5:9b | Prompt eval (1.7k tok) | qwen3:8b @32k ctx |
|---|---|---|---|---|---|---|---|---|
| A0 (prod today) | `ollama-arc-sycl:3.3.4-fixed` (0.18.0) | off | 15.6 (84% GPU) | 21.2 | 19.3 (46% GPU) | — | 657 tok/s | **8.3 — 0% GPU (CPU)** |
| A1 | same | on² | 16.3 (84% GPU) | 21.2 | 19.7 (46% GPU) | 1.2 | 649 tok/s | 8.6 — 0% GPU |
| B0 / C0 | 0.40.19 SYCL / Vulkan | off | fails: `quantized V cache requires flash_attn` | | | | | |
| B1 | eleiton `ollama-sycl` 3.4.12 (0.40.19) | on | 38.2 | 31.2 | 31.3 (92% GPU) | 31.8 | **1162 tok/s** | 31.4 — 100% GPU |
| **C1** | stock `ollama/ollama:0.40.19` + `OLLAMA_VULKAN=1` | on | **40.9** | **38.6** | 27.5 (86% GPU) | **35.0** | 696 tok/s | **39.0 — 100% GPU** |

Generation in tok/s, warm. 100% GPU unless noted.

Notes:
- **0.18 never quantised the KV cache**: logs show `quantized kv cache requested but flash attention disabled` and `flash attention enabled but not supported by gpu`. KV ran at f16 → llama3.1 and phi3 spilled to CPU at 32k×2, and qwen3:8b at 32k ran entirely on CPU (the old "~8 tok/s reasoning mode" figure was CPU speed).
- On 0.40 with FA + q8_0, every 8–9B model fits fully on GPU at 32k context with 2 slots. phi3:mini still spills (no GQA → huge KV); it's legacy anyway.
- qwen3.5:9b (issue #19) works on 0.40 on both backends; on 0.18 it doesn't hang but crawls at 1.2 tok/s.
- SYCL wins prompt processing by ~1.6–1.7× (noisy). Vulkan wins generation on the 8–9B models by 7–24%; phi3:mini is the exception, 12% slower on Vulkan (it spills more to CPU). For a 1.7k-token prompt + 64-token answer, wall time was 3.9 s (SYCL) vs 4.3 s (Vulkan).
- First-ever load on SYCL 0.40 took ~80 s (kernel JIT); Vulkan ~5 s.
- ¹ **`qwen3:8b-nothink` still thinks**: `SYSTEM /no_think` is ineffective — "What is 2+2?" produced 266 hidden thinking tokens. Only the request field `"think": false` works (verified on 0.18 and 0.40). `PARAMETER think false` is rejected by both 0.18 and 0.40 (`unknown parameter 'think'`). The tok/s above are still valid (thinking tokens are generated tokens).
- ² FA requested but 0.18 SYCL refused it ("not supported by gpu"), so A1 ≈ A0.

---

## Template for Future Runs

```
### YYYY-MM-DD — <what changed>

**Stack:** <image> · Ollama <version> · <backend>
**Config:** <layers on GPU> · <ctx> · <quant>
**Prompt:** <description>

| Model | Params | Quant | VRAM | Cold tok/s | Warm tok/s | Prompt eval (warm) |
|-------|--------|-------|------|-----------|-----------|-------------------|
| `model:tag` | xB | Qx_K_M | x GB | x.x | **x.x** | ~x tok/s |

Notes:
-
```

### 2026-11-30 — Production cutover check (C1 config, live)

`./manage.sh bench --models qwen3:8b,llama3.1:8b` straight after the cutover: qwen3:8b **38.7**, llama3.1:8b **40.9** tok/s warm, both 100% GPU. qwen3:8b at 32k context 38.0 tok/s, 100% GPU. This matches the C1 row.

**Co-residency:** at 32k × 2 slots, llama3.1:8b takes 9.3 GB and qwen3:8b 10.2 GB of the 14.3 GiB free. Only one 8B model stays loaded: loading one evicts the other (~2–3 s reload). `OLLAMA_MAX_LOADED_MODELS=3` only helps with small models.
