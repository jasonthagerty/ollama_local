#!/usr/bin/env python3
"""Ollama benchmark harness. Stdlib only. Appends one JSON line per measurement."""
import argparse, json, os, time, urllib.request, sys

def call(base, path, body=None, timeout=600):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())

def unload_all(base):
    for m in call(base, "/api/ps").get("models", []):
        call(base, "/api/generate", {"model": m["name"], "keep_alive": 0})
    for _ in range(30):
        if not call(base, "/api/ps").get("models"): return
        time.sleep(1)

GEN = "Write a detailed, multi-paragraph essay on the history of the printing press and its effect on European society."
PARA = ("Home automation systems monitor sensors, lights, thermostats and locks. Each entity reports a state "
        "and attributes; automations react to state changes, schedules and events. ")

def gen(base, model, prompt, num_predict, num_ctx=None, timeout=600):
    opts = {"num_predict": num_predict, "temperature": 0, "seed": 42}
    if num_ctx: opts["num_ctx"] = num_ctx
    t = time.time()
    r = call(base, "/api/generate", {"model": model, "prompt": prompt, "stream": False, "options": opts}, timeout)
    wall = time.time() - t
    ev, ed = r.get("eval_count", 0), r.get("eval_duration", 1)
    pc, pd = r.get("prompt_eval_count", 0), r.get("prompt_eval_duration", 1)
    return {"wall_s": round(wall, 2), "load_s": round(r.get("load_duration", 0) / 1e9, 2),
            "eval_count": ev, "gen_tps": round(ev / (ed / 1e9), 2) if ev else 0,
            "prompt_count": pc, "prompt_tps": round(pc / (pd / 1e9), 1) if pc else 0,
            "sample": r.get("response", "")[:160].replace("\n", " ")}

def gpu_frac(base, model):
    for m in call(base, "/api/ps").get("models", []):
        if m["name"] == model:
            return {"size_gb": round(m["size"] / 1e9, 2), "vram_gb": round(m["size_vram"] / 1e9, 2),
                    "gpu_pct": round(100 * m["size_vram"] / m["size"], 1) if m["size"] else 0,
                    "ctx": m.get("context_length")}
    return {}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:11434")
    ap.add_argument("--label", required=True)
    ap.add_argument("--models", default="llama3.1:8b,qwen3:8b,phi3:mini")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--out", required=True)
    ap.add_argument("--fit-model", default="qwen3:8b")
    ap.add_argument("--fit-ctx", type=int, default=32768)
    ap.add_argument("--long-model", default="qwen3:8b")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--models-only", action="store_true")
    a = ap.parse_args()
    ver = call(a.base, "/api/version")["version"]
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    out = open(a.out, "a")
    def emit(rec):
        rec.update(label=a.label, version=ver, ts=time.strftime("%Y-%m-%dT%H:%M:%S"))
        out.write(json.dumps(rec) + "\n"); out.flush(); print(json.dumps(rec), flush=True)

    for model in [m for m in a.models.split(",") if m]:
        try:
            unload_all(a.base)
            first = gen(a.base, model, "Say hello.", 8, timeout=a.timeout)   # includes any JIT/kernel compile
            emit({"model": model, "kind": "first_load", **first})
            unload_all(a.base)
            emit({"model": model, "kind": "cold", **gen(a.base, model, GEN, 256, timeout=a.timeout)})
            for i in range(a.runs):
                emit({"model": model, "kind": "warm", "run": i, **gen(a.base, model, GEN, 256, timeout=a.timeout)})
            emit({"model": model, "kind": "residency", **gpu_frac(a.base, model)})
        except Exception as e:
            emit({"model": model, "kind": "error", "error": repr(e)})
            return 2   # runner may be wedged; caller restarts container

    if a.models_only:
        unload_all(a.base); return 0
    try:  # long prompt (~1.5k tokens), nonce prefix defeats prompt cache
        unload_all(a.base)
        gen(a.base, a.long_model, "Say hello.", 8, timeout=a.timeout)
        for i in range(a.runs):
            p = f"[run {i} {time.time()}] " + PARA * 50 + "\nSummarise the above in one sentence."
            emit({"model": a.long_model, "kind": "long_prompt", "run": i, **gen(a.base, a.long_model, p, 64, timeout=a.timeout)})
    except Exception as e:
        emit({"model": a.long_model, "kind": "error", "error": repr(e)})

    try:  # VRAM fit at production context (OLLAMA_NUM_PARALLEL multiplies this)
        unload_all(a.base)
        r = gen(a.base, a.fit_model, GEN, 128, num_ctx=a.fit_ctx, timeout=a.timeout)
        emit({"model": a.fit_model, "kind": "fit", "num_ctx": a.fit_ctx, **r, **gpu_frac(a.base, a.fit_model)})
    except Exception as e:
        emit({"model": a.fit_model, "kind": "error", "error": repr(e)})
    unload_all(a.base)
    return 0

if __name__ == "__main__":
    sys.exit(main())
