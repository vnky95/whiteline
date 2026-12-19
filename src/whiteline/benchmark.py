"""Compare llama-server configurations using streamed chat requests."""
from contextlib import contextmanager
import http.client
import json
from pathlib import Path
from statistics import median
import tempfile
from threading import Thread
from time import monotonic

from . import calibration, llamacpp
from .gateway import Gateway, HOST, Workers
from .gguf import check_draft
from .hardware import detect

PROMPTS = {
    "chat": "Explain why tomato leaves turn yellow. Give practical advice in 350 words.",
    "code": "Write Python code defining a dataclass for a product with 12 fields and serialization methods.",
    "edit": "Rename this function to products. Preserve every line and return all the code.\n"
            + "def records():\n" + "".join(f"    print('item {i}')\n" for i in range(40)),
}


@contextmanager
def server(command, adaptive=False, draft=None, *, cancellation=None):
    if not adaptive:
        workers = Workers(command, None, cancellation=cancellation)
        try:
            yield workers.get("base"), workers.startup
        finally:
            workers.close()
        return

    with tempfile.TemporaryDirectory() as directory:
        with Gateway(0, Path(directory) / "adaptive.json", command, draft, cancellation=cancellation) as gateway:
            gateway.workers.get("base")
            thread = Thread(target=gateway.serve_forever)
            thread.start()
            try:
                yield gateway.server_port, gateway.workers.startup
            finally:
                gateway.shutdown()
                thread.join()


def measure(port, prompt, tokens):
    body = json.dumps({
        "model": "whiteline-local",
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_tokens": tokens,
        "temperature": 0,
        "cache_prompt": False,
        "chat_template_kwargs": {"enable_thinking": False},
    })
    conn = http.client.HTTPConnection(HOST, port, timeout=180)
    started = monotonic()
    first = timing = usage = finish = None
    elapsed = None
    try:
        conn.request("POST", "/v1/chat/completions", body, {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"Benchmark request failed (HTTP {response.status}): "
                             + response.read(512).decode(errors="replace"))
        mode = response.getheader("X-Optimizer-Mode") or "base"
        for line in iter(response.readline, b""):
            if not line.startswith(b"data:"):
                continue
            received = monotonic()
            data = line[5:].strip()
            if data == b"[DONE]":
                elapsed = received - started
                break
            event = json.loads(data)
            for choice in event.get("choices", []):
                delta = choice.get("delta", {})
                if first is None and (delta.get("content") or delta.get("reasoning_content")):
                    first = received - started
                finish = choice.get("finish_reason") or finish
            timing = event.get("timings") or timing
            usage = event.get("usage") or usage
    except http.client.HTTPException as exc:
        raise ValueError(f"Benchmark stream failed: {exc}") from exc
    finally:
        conn.close()
    if elapsed is None or first is None or not finish:
        raise ValueError("Benchmark stream ended without a complete response with generated text")
    timing = timing or {}
    count = (usage or {}).get("completion_tokens") or timing.get("predicted_n")
    speed = timing.get("predicted_per_second")
    return {"mode": mode, "ttft_s": first, "total_s": elapsed,
            "decode_tps": speed if isinstance(speed, (int, float)) and 0 < speed < 100000 else None,
            "completion_tokens": count, "finish_reason": finish}


def summarize(samples):
    result = {}
    for field in ("ttft_s", "total_s", "decode_tps"):
        values = [sample[field] for sample in samples if sample[field] is not None]
        result["median_" + field] = median(values) if values else None
    return result


def calibrate_batch(model, executable, threads, batch_counts, context, tokens, repetitions, progress):
    """Compare CPU prompt processing at a fixed generation thread count."""
    if not 1 <= repetitions <= 5 or not 8 <= tokens <= 512:
        raise ValueError("Use 8–512 tokens and 1–5 repetitions")
    logical_cpus = detect().get("logical_cpus") or 1
    threads = min(8, logical_cpus) if threads is None else threads
    counts = list(dict.fromkeys([threads, *batch_counts]))
    if any(not 1 <= count <= logical_cpus for count in counts):
        raise ValueError(f"Thread counts must be between 1 and {logical_cpus}")
    if len(counts) > 4:
        raise ValueError("Use at most four distinct thread counts including the baseline")

    commands = {
        count: llamacpp.command(model, executable, backend="cpu", threads=threads,
                               threads_batch=count, context=context, port=1)
        + ["-a", "whiteline-local", "-np", "1", "-fa", "on"]
        for count in counts
    }
    samples = {count: [] for count in counts}
    # The edit prompt includes source code, giving each run measurable prefill work.
    # Reverse order every other round to reduce order bias.
    for round_index in range(repetitions):
        for count in counts if round_index % 2 == 0 else reversed(counts):
            progress(f"Measuring {threads} generation / {count} prompt-processing threads")
            with server(commands[count]) as (port, startup):
                sample = measure(port, PROMPTS["edit"], tokens)
            samples[count].append({"model_startup_s": startup, **sample})
    results = [
        {"threads_batch": count, "samples": samples[count], **summarize(samples[count])}
        for count in counts
    ]
    return {"metric": "median time to first generated content", "workload": "edit",
            "context": context, "token_limit": tokens, "threads": threads,
            "baseline_threads_batch": threads,
            "fastest_threads_batch": min(results, key=lambda r: r["median_ttft_s"])["threads_batch"],
            "results": results}


def run(model, executable, context, profile_dir, draft, workload, tokens, repetitions, progress,
        *, cancellation=None):
    if not 1 <= repetitions <= 5 or not 8 <= tokens <= 512:
        raise ValueError("Use 8–512 tokens and 1–5 repetitions")
    if draft:
        check_draft(model, draft)
    config = calibration.load_profile(model, executable, profile_dir)
    raw = llamacpp.command(model, executable, context=context, port=1)
    raw += ["-a", "whiteline-local", "-np", "1"]
    build = llamacpp.version(raw[0])
    calibrated = raw + calibration.launch_options(config) if config else raw
    arms = [("llama_cpp", raw, False)]
    if config:
        arms.append(("whiteline_calibrated", calibrated, False))
    else:
        progress("No matching profile. Run whiteline optimize to include calibrated settings.")
    arms.append(("whiteline_adaptive", calibrated, True))

    results = {}
    workloads = PROMPTS if workload == "all" else (workload,)
    names = dict(zip(("llama_cpp", "whiteline_calibrated", "whiteline_adaptive"),
                     ("llama.cpp default", "Whiteline calibrated", "Whiteline adaptive")))
    for index, (name, command, adaptive) in enumerate(arms, 1):
        label = f"Configuration {index}/{len(arms)} · {names[name]}"
        progress(f"{label} · loading model")
        with server(command, adaptive, draft, cancellation=cancellation) as (port, startup):
            measurements = {}
            for task in workloads:
                samples = []
                for repeat in range(1, repetitions + 1):
                    if cancellation is not None:
                        cancellation.check()
                    progress(f"{label} · {task} run {repeat}/{repetitions}")
                    try:
                        samples.append(measure(port, PROMPTS[task], tokens))
                    finally:
                        if cancellation is not None:
                            cancellation.check()
                measurements[task] = {"samples": samples, **summarize(samples)}
        # The report omits local paths and request/response text so it can be shared.
        results[name] = {"model_startup_s": startup, "workloads": measurements}
    return {"schema": 1, "host": detect(), "llama_cpp_version": build,
            "model": {"file": Path(model).name, "bytes": Path(model).stat().st_size},
            "draft": {"file": draft.name, "bytes": draft.stat().st_size} if draft else None,
            "context": context, "token_limit": tokens, "repetitions": repetitions,
            "calibrated_config": config, "results": results}
