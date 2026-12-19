"""Bounded decode calibration and hardware-specific profiles."""
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from .hardware import detect
from . import llamacpp

SCHEMA = 1


def locate_bench(value=None):
    name = value or os.environ.get("WHITELINE_BENCH") or "llama-bench"
    path = shutil.which(name)
    if not path:
        raise ValueError("llama-bench not found. Pass --bench PATH.")
    return path


def stamp(path):
    p = Path(path).resolve()
    s = p.stat()
    return {"path": str(p), "size": s.st_size, "mtime_ns": s.st_mtime_ns}


def gpu_devices(server):
    listing = llamacpp.devices(server)
    return [{"id": m.group(1), "name": re.split(r"\s+\(\d+ MiB", m.group(2))[0].strip()}
            for line in listing.splitlines()
            if (m := re.match(r"^\s*([A-Za-z][\w-]*\d+):\s*(.+)$", line))]


def identity(model, server):
    exe = llamacpp.locate_server(server)
    return {"schema": SCHEMA, "model": stamp(model), "host": detect(),
            "server": stamp(exe), "devices": gpu_devices(exe)}


def profile_path(identity, directory=None):
    root = Path(directory or os.environ.get("WHITELINE_HOME") or Path.home() / ".cache" / "whiteline")
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    return root / "profiles" / (digest + ".json")


def candidates(host, devices, threads=None, gpu=True):
    count = host.get("logical_cpus") or 1
    values = threads if threads is not None else sorted({min(count, n) for n in (4, 8, 12)})
    if not values or any(n < 1 or n > count for n in values):
        raise ValueError(f"Thread counts must be between 1 and {count}")
    configs = [{"device": "none", "gpu_layers": 0, "threads": n, "flash": "on"}
               for n in dict.fromkeys(values)]
    if gpu:
        configs.extend({"device": d["id"], "gpu_layers": 99, "threads": min(8, count), "flash": "on"}
                       for d in devices[:2])
    return configs


def measure(bench, model, config, tokens, repetitions, *, cancellation=None):
    args = [bench, "--offline", "-m", str(Path(model).resolve()), "-p", "0",
            "-n", str(tokens), "-r", str(repetitions), "-t", str(config["threads"]),
            "-dev", config["device"], "-ngl", str(config["gpu_layers"]),
            "-fa", config["flash"], "-o", "jsonl"]
    if cancellation is None:
        run = subprocess.run(args, capture_output=True, text=True, timeout=300,
                             creationflags=llamacpp.NO_CONSOLE)
    else:
        process = cancellation.start(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, creationflags=llamacpp.NO_CONSOLE)
        try:
            with process:
                try:
                    stdout, stderr = process.communicate(timeout=300)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.communicate()
                    raise
                cancellation.check()
                run = subprocess.CompletedProcess(args, process.returncode, stdout, stderr)
        finally:
            cancellation.release(process)
    if run.returncode:
        raise ValueError((run.stderr or run.stdout)[-1200:])
    rows = [json.loads(line) for line in run.stdout.splitlines() if line.strip()]
    if len(rows) != 1 or rows[0].get("n_gen") != tokens or rows[0].get("n_prompt") != 0:
        raise ValueError("Unexpected llama-bench result")
    row = rows[0]
    if row.get("n_threads") != config["threads"] or row.get("n_gpu_layers") != config["gpu_layers"]:
        raise ValueError("llama-bench changed requested settings")
    samples = row.get("samples_ts") or [row["avg_ts"]]
    if not all(isinstance(x, (float, int)) and 0 < x < 10000 for x in samples):
        raise ValueError("Invalid benchmark speed")
    return {"config": config, "samples_tps": samples, "mean_tps": sum(samples)/len(samples),
            "build_commit": row.get("build_commit")}


def optimize(model, server=None, bench=None, threads=None, gpu=True, tokens=32,
             repetitions=2, directory=None, progress=print, *, cancellation=None):
    if not 8 <= tokens <= 512 or not 1 <= repetitions <= 5:
        raise ValueError("Use 8–512 tokens and 1–5 repetitions")
    ident = identity(model, server)
    exe = locate_bench(bench)
    results, failures = [], []
    configs = candidates(ident["host"], ident["devices"], threads, gpu)
    measure_options = {"cancellation": cancellation} if cancellation is not None else {}
    for index, config in enumerate(configs, 1):
        device = "CPU" if config["device"] == "none" else config["device"]
        progress(f"Candidate {index}/{len(configs)} · {device} · {config['threads']} threads")
        try:
            results.append(measure(exe, model, config, tokens, repetitions, **measure_options))
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            failures.append({"config": config, "error": str(exc)})
            progress(f"Skipped: {exc}")
    if not results:
        raise ValueError("All benchmark configurations failed")
    results.sort(key=lambda r: r["mean_tps"], reverse=True)
    profile = {"schema": SCHEMA, "identity": ident, "bench": stamp(exe),
               "tokens": tokens, "repetitions": repetitions, "metric": "mean decode tokens/s",
               "selected": results[0]["config"], "results": results, "failures": failures}
    path = profile_path(ident, directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Unique temp file allows simultaneous calibrations without partial JSON reads.
    import tempfile
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=path.parent,
                                     suffix=".tmp", delete=False) as f:
        tmp = Path(f.name)
        json.dump(profile, f, indent=2)
    try:
        with cancellation.pending() if cancellation is not None else nullcontext():
            tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return path, profile


def _selected_config(profile, ident):
    if (not isinstance(profile, dict) or profile.get("schema") != SCHEMA
            or profile.get("identity") != ident):
        return None
    selected = profile.get("selected", {})
    allowed = {"none"} | {d["id"] for d in ident["devices"]}
    if (selected.get("device") not in allowed or selected.get("flash") != "on"
            or type(selected.get("threads")) is not int or selected["threads"] < 1
            or selected.get("gpu_layers") != (0 if selected.get("device") == "none" else 99)):
        return None
    return selected


def _same_model_location(saved, current):
    saved_model = saved.get("model")
    current_model = current.get("model")
    if not isinstance(saved_model, dict) or not isinstance(current_model, dict):
        return False
    saved_path = saved_model.get("path")
    current_path = current_model.get("path")
    return (isinstance(saved_path, str) and isinstance(current_path, str)
            and os.path.normcase(os.path.normpath(saved_path))
            == os.path.normcase(os.path.normpath(current_path)))


def _stale_reason(saved, current):
    if saved.get("schema") != current.get("schema"):
        return "The saved calibration uses an older profile format."
    if saved.get("model") != current.get("model"):
        return "The model file changed since calibration."
    if saved.get("host") != current.get("host"):
        return "The hardware fingerprint changed since calibration."
    if saved.get("server") != current.get("server"):
        return "The llama-server executable changed since calibration."
    if saved.get("devices") != current.get("devices"):
        return "The available compute devices changed since calibration."
    return "The saved profile format or settings are no longer supported."


def profile_diagnostics(model, server=None, directory=None):
    """Describe whether a saved decode profile applies to the current setup."""
    ident = identity(model, server)
    path = profile_path(ident, directory)
    if path.is_file():
        try:
            profile = json.loads(path.read_text(encoding="utf8"))
        except (OSError, ValueError):
            return {"state": "unusable", "reason": "The matching profile file could not be read.",
                    "config": None}
        if not isinstance(profile, dict):
            return {"state": "unusable", "reason": "The matching profile has an invalid structure.",
                    "config": None}
        selected = _selected_config(profile, ident)
        if selected:
            return {"state": "applied", "reason": None, "config": selected}
        return {"state": "unusable", "reason": "The matching profile contains unsupported settings.",
                "config": None}

    profile_dir = path.parent
    stale = []
    try:
        for candidate in profile_dir.glob("*.json"):
            try:
                profile = json.loads(candidate.read_text(encoding="utf8"))
            except (OSError, ValueError):
                continue
            if not isinstance(profile, dict):
                continue
            saved = profile.get("identity")
            if not isinstance(saved, dict) or not _same_model_location(saved, ident):
                continue
            stale.append((candidate.stat().st_mtime_ns, _stale_reason(saved, ident)))
    except OSError:
        return {"state": "unavailable", "reason": "Saved profiles could not be inspected.",
                "config": None}
    if stale:
        _, reason = max(stale)
        return {"state": "stale", "reason": reason, "config": None}
    return {"state": "missing", "reason": "No saved profile matches this setup.", "config": None}


def load_profile(model, server=None, directory=None):
    ident = identity(model, server)
    path = profile_path(ident, directory)
    if not path.is_file():
        return None
    profile = json.loads(path.read_text(encoding="utf8"))
    return _selected_config(profile, ident)



def launch_options(config):
    return ["--device", config["device"], "-ngl", str(config["gpu_layers"]),
            "-t", str(config["threads"]), "-fa", config["flash"]]
