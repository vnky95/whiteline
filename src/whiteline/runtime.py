"""Resolve the local llama.cpp launch plan used by the CLI and desktop."""
import subprocess

from . import calibration, llamacpp
from .gguf import inspect_gguf


def launch_plan(
    model, *, server=None, backend=None, threads=None, threads_batch=None,
    context=8192, host="127.0.0.1", port=8080, profile_dir=None, use_profile=True,
    progress=print,
):
    inspect_gguf(model)
    config = None
    profile_status = {"state": "disabled", "reason": None, "config": None}
    if use_profile and backend is None and threads is None:
        try:
            config = calibration.load_profile(model, server, profile_dir)
            if config:
                profile_status = {"state": "applied", "reason": None, "config": config}
            else:
                profile_status = calibration.profile_diagnostics(model, server, profile_dir)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            progress(f"Profile lookup unavailable: {exc}")
            profile_status = {"state": "unavailable",
                              "reason": "Saved calibration could not be checked.", "config": None}
    elif not use_profile:
        profile_status = {"state": "disabled", "reason": "Profile use was disabled.", "config": None}
    else:
        profile_status = {"state": "disabled",
                          "reason": "Explicit launch settings take precedence over saved profiles.",
                          "config": None}
    argv = llamacpp.command(
        model, server, backend or "auto", threads, context, host, port,
        threads_batch=threads_batch,
    )
    if config:
        argv += calibration.launch_options(config) + ["-np", "1"]
    return {"argv": argv, "profile_applied": bool(config), "profile_status": profile_status}
