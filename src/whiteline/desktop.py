"""Whiteline Desktop workflows for llama.cpp and Ollama."""
import socket
import sys

from . import benchmark, calibration, doctor
from .ollama import OllamaProvider
from .gguf import inspect_gguf
from .runtime import launch_plan


def main():
    try:
        from .desktop_window import run
    except ModuleNotFoundError as exc:
        if exc.name != "PySide6":
            raise
        message = 'Desktop support requires Qt. Install with python -m pip install "whiteline[desktop]".'
        if sys.platform == "win32":
            from ctypes import windll

            windll.user32.MessageBoxW(None, message, "Whiteline Desktop", 0x10)
        else:
            print(message, file=sys.stderr)
        return 1
    return run()


def check(model, progress):
    report = doctor.run(model)
    lines = []
    labels = {
        "gguf": "GGUF metadata", "llama_server": "llama-server",
        "llama_bench": "llama-bench", "devices": "Compute devices",
    }
    for key in ("gguf", "llama_server", "llama_bench", "devices"):
        if key not in report["checks"]:
            continue
        item = report["checks"][key]
        detail = item.get("error", "")
        if item["ok"]:
            value = item["result"]
            if key == "gguf":
                detail = f"{value['architecture']} / {value['size_bytes'] / 2**30:.2f} GiB"
            elif key == "devices":
                detail = ", ".join(device["name"] for device in value) or "CPU only"
            else:
                detail = next(
                    (line for line in value.splitlines() if line.startswith("version:")),
                    value.splitlines()[0] if value else "Detected",
                )
        lines.append(f"{labels[key]}  {'OK' if item['ok'] else 'Failed'}  ·  {detail}")
    status = "Setup checks passed" if report["ok"] else "Setup needs attention"
    return status, "\n".join(lines)


def calibrate(model, progress, cancellation):
    inspect_gguf(model)
    _, profile = calibration.optimize(model, progress=progress, cancellation=cancellation)
    selected = profile["selected"]
    best = next(result for result in profile["results"] if result["config"] == selected)
    device = "CPU" if selected["device"] == "none" else selected["device"]
    settings = f"{device} · {selected['threads']} threads · Flash Attention on"
    if selected["gpu_layers"]:
        settings += f" · {selected['gpu_layers']} GPU layers"
    samples = best["samples_tps"]
    spread = f"{min(samples):.2f}–{max(samples):.2f} tokens/s across {len(samples)} runs"
    summary = (f"Recommended: {settings} · {best['mean_tps']:.2f} tokens/s average "
               f"({spread}).")
    lines = [summary, "Other measured candidates:"]
    for result in profile["results"]:
        config = result["config"]
        candidate_device = "CPU" if config["device"] == "none" else config["device"]
        candidate = f"{candidate_device} · {config['threads']} threads"
        if config["gpu_layers"]:
            candidate += f" · {config['gpu_layers']} GPU layers"
        marker = "Recommended" if config == selected else "Measured"
        lines.append(f"{marker}: {candidate} · {result['mean_tps']:.2f} tokens/s")
    failed = len(profile["failures"])
    if failed:
        lines.append(f"Skipped {failed} candidate(s). See Activity for details.")
    return "Calibration complete · best measured settings saved", "\n".join(lines)


def compare(model, context, progress, cancellation):
    inspect_gguf(model)
    report = benchmark.run(
        model, None, context, None, None, "chat", 64, 2, progress, cancellation=cancellation,
    )
    names = {
        "llama_cpp": "llama.cpp default",
        "whiteline_calibrated": "Whiteline calibrated",
        "whiteline_adaptive": "Whiteline adaptive",
    }
    rows = []
    baseline = report["results"].get("llama_cpp", {}).get("workloads", {}).get("chat", {})
    baseline_speed = baseline.get("median_decode_tps")
    for mode, result in report["results"].items():
        chat = result["workloads"]["chat"]
        speed = chat["median_decode_tps"]
        delta = "Baseline" if mode == "llama_cpp" else "Unavailable"
        if mode != "llama_cpp" and isinstance(speed, (int, float)) and baseline_speed:
            percent = (speed / baseline_speed - 1) * 100
            delta = f"{percent:+.1f}%"
        config = report.get("calibrated_config") if mode != "llama_cpp" else None
        name = names[mode]
        if config and mode == "whiteline_calibrated":
            device = "CPU" if config["device"] == "none" else config["device"]
            name += f" · {device}, {config['threads']} threads"
            if config["gpu_layers"]:
                name += f", {config['gpu_layers']} GPU layers"
        samples = [sample.get("decode_tps") for sample in chat["samples"]
                   if isinstance(sample.get("decode_tps"), (int, float))]
        sample_range = f"{min(samples):.2f}–{max(samples):.2f}" if samples else "Unavailable"
        rows.append((
            name, f"{speed:.2f}" if speed is not None else "Unavailable", delta, sample_range,
            f"{chat['median_ttft_s']:.2f}", f"{chat['median_total_s']:.2f}",
        ))
    if not report.get("calibrated_config"):
        summary = "No matching calibration profile was available. Run Calibrate to measure optimized settings."
    else:
        calibrated = report["results"].get("whiteline_calibrated", {}).get("workloads", {}).get("chat", {})
        measured_speed = calibrated.get("median_decode_tps")
        if measured_speed is None or baseline_speed is None:
            summary = "Calibration comparison was unavailable; see the measured rows below."
        else:
            change = (measured_speed / baseline_speed - 1) * 100 if baseline_speed else 0
            comparison = (f"{abs(change):.1f}% faster" if change > 0 else
                          f"{abs(change):.1f}% slower" if change < 0 else "no measurable change")
            summary = (f"Calibrated settings measured {measured_speed:.2f} tokens/s vs "
                       f"{baseline_speed:.2f} default ({comparison}). "
                       f"Median of {report['repetitions']} requests; the range column shows run-to-run spread.")
    return {"rows": rows, "summary": summary}



def ollama_models(host="http://127.0.0.1:11434", progress=None):
    return OllamaProvider(host).list_models()


def check_ollama(model=None, progress=None, host="http://127.0.0.1:11434"):
    provider = OllamaProvider(host)
    provider.check()
    models = provider.list_models()
    names = [item["name"] for item in models]
    if model and model not in names:
        raise ValueError(
            f"Model '{model}' is not installed in Ollama. Pull it with `ollama pull {model}` first."
        )
    detail = f"Ollama ready · {len(names)} installed model(s) · {host}"
    if model:
        detail += f" · {model} selected"
    return "Ollama setup passed", detail


def compare_ollama(model, context, progress, cancellation=None, host="http://127.0.0.1:11434"):
    if not model.strip():
        raise ValueError("Select or enter a model installed in Ollama.")
    report = OllamaProvider(host).benchmark(model.strip(), context=context, tokens=64,
                                            repetitions=2, progress=progress,
                                            cancellation=cancellation)
    samples = report["samples"]
    speeds = [sample["decode_tps"] for sample in samples if sample["decode_tps"] is not None]
    speed = report["median_decode_tps"]
    row = (f"Ollama · {model}", f"{speed:.2f}" if speed is not None else "Unavailable", "—",
           f"{min(speeds):.2f}–{max(speeds):.2f}" if speeds else "Unavailable",
           f"{report['median_ttft_s']:.2f}", f"{report['median_total_s']:.2f}")
    summary = ("Ollama's timing fields provide decode speed; first-output and total latency "
               "include API and model-loading effects. Compare providers only with the same "
               "model, prompt, context, and warm/cold state.")
    return {"rows": [row], "summary": summary}


def prepare_ollama(model, port=11434, progress=print):
    host = f"http://127.0.0.1:{port}"
    provider = OllamaProvider(host)
    provider.check()
    names = {item["name"] for item in provider.list_models()}
    if model not in names:
        raise ValueError(
            f"Model '{model}' is not installed in Ollama. Pull it with `ollama pull {model}` first."
        )
    return {"provider": "ollama", "host": host, "model": model}

def prepare_server(model, context, port, progress):
    plan = launch_plan(model, context=context, port=port, progress=progress)
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError as exc:
            raise ValueError(f"Port {port} is unavailable. Choose a different local port.") from exc
    return plan


if __name__ == "__main__":
    raise SystemExit(main())
