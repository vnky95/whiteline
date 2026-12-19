"""Optional live check. Set WHITELINE_TEST_MODEL to a local GGUF path."""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request


def main():
    model = os.environ["WHITELINE_TEST_MODEL"]
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen([sys.executable, "-m", "whiteline", "serve", model,
                             "--backend", "cpu", "--threads", "8", "--port", str(port)])
    try:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"Server exited with {proc.returncode}")
            try:
                with urllib.request.urlopen(url + "/health", timeout=2) as response:
                    if response.status == 200:
                        break
            except (OSError, urllib.error.URLError):
                time.sleep(.5)
        else:
            raise TimeoutError("Server did not become ready")
        body = json.dumps({"prompt": "The capital of France is", "n_predict": 8,
                           "temperature": 0}).encode()
        req = urllib.request.Request(url + "/completion", data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as response:
            result = json.load(response)
        print("Live generation:", repr(result["content"]))
    finally:
        if proc.poll() is None:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], check=False, capture_output=True)
            else:
                proc.terminate()
            proc.wait(timeout=10)


if __name__ == "__main__":
    main()


