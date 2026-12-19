"""Build llama.cpp commands without invoking a shell."""
import os
import shutil
from pathlib import Path
import subprocess


NO_CONSOLE = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def locate_server(value=None):
    candidate = value or os.environ.get("WHITELINE_SERVER") or "llama-server"
    found = shutil.which(candidate)
    if not found and Path(candidate).is_file():
        found = str(Path(candidate).resolve())
    if not found:
        raise ValueError("llama-server not found. Install llama.cpp or pass --server PATH.")
    return found


def command(model, server=None, backend="auto", threads=None, context=8192, host="127.0.0.1", port=8080,
            *, threads_batch=None):
    model = Path(model).resolve()
    if not model.is_file():
        raise ValueError(f"Model does not exist: {model}")
    if context < 1 or not 1 <= port <= 65535 or (threads is not None and threads < 1):
        raise ValueError("Context and threads must be positive and port must be 1–65535")
    if threads_batch is not None and threads_batch < 1:
        raise ValueError("Prompt-processing threads must be positive")
    args = [locate_server(server), "-m", str(model), "-c", str(context),
            "--host", host, "--port", str(port)]
    if backend == "cpu":
        args += ["--device", "none", "-ngl", "0"]
    elif backend != "auto":
        raise ValueError("Backend must be auto or cpu")
    if threads is not None:
        args += ["-t", str(threads)]
    if threads_batch is not None:
        args += ["-tb", str(threads_batch)]
    return args


def devices(server=None):
    result = subprocess.run([locate_server(server), "--list-devices"], text=True,
                            capture_output=True, creationflags=NO_CONSOLE, timeout=30, check=True)
    return (result.stdout + result.stderr).strip()



def version(executable):
    result = subprocess.run([executable, "--version"], text=True, capture_output=True,
                            timeout=15, check=True)
    return (result.stdout + result.stderr).strip()
