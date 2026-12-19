"""Check local setup without loading a model."""
import subprocess

from . import calibration, llamacpp
from .gguf import inspect_gguf
from .hardware import detect


def run(model=None, server=None, bench=None):
    checks = {}

    def check(name, probe):
        try:
            checks[name] = {"ok": True, "result": probe()}
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            detail = getattr(exc, "stderr", None)
            checks[name] = {"ok": False, "error": detail.strip()[-512:] if detail else str(exc)}

    check("llama_server", lambda: llamacpp.version(llamacpp.locate_server(server)))
    check("llama_bench", lambda: llamacpp.version(calibration.locate_bench(bench)))
    if checks["llama_server"]["ok"]:
        check("devices", lambda: calibration.gpu_devices(server))
    if model:
        check("gguf", lambda: inspect_gguf(model))
    return {"ok": all(item["ok"] for item in checks.values()), "hardware": detect(), "checks": checks}
