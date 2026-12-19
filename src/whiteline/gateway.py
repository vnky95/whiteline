"""Local adaptive proxy for llama-server."""
import ctypes
import signal
import sys
import http.client
import json
import os
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import gzip

from .policy import Policy, classify

HOST = "127.0.0.1"
OPTIONS = {
    "base": [],
    "draft": ["--spec-type","draft-simple","--spec-draft-n-max","3"],
    "ngram": ["--spec-type","ngram-simple","--spec-ngram-simple-size-n","4","--spec-ngram-simple-size-m","6"],
}
GENERATE = {"/completion","/completions","/v1/completions","/v1/chat/completions",
            "/chat/completions","/v1/responses","/responses"}
POST = GENERATE | {"/tokenize","/detokenize","/apply-template","/infill","/v1/messages"}


def supervise_children():
    # Non-inheritable handle lives until this Python process exits, including console close.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = ctypes.c_void_p
    job = ctypes.c_void_p(kernel.CreateJobObjectW(None, None))
    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION on x64. LimitFlags is at byte 16.
    info = ctypes.create_string_buffer(144)
    ctypes.c_uint32.from_buffer(info, 16).value = 0x2000
    if not (job.value and kernel.SetInformationJobObject(job, 9, info, len(info))
            and kernel.AssignProcessToJobObject(job, ctypes.c_void_p(-1))):
        raise ctypes.WinError(ctypes.get_last_error())


class Workers:
    def __init__(self, command, draft, *, cancellation=None):
        self.cancellation = cancellation
        self.command = command
        self.draft = draft
        self.startup = 0.0
        self.base_startup = 0.0
        self.active = None
        self.failed_until = {}

    def close(self):
        if self.active:
            _, p, _ = self.active
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
            if self.cancellation is not None:
                self.cancellation.release(p)
            self.active = None

    def get(self, mode):
        if self.cancellation is not None:
            self.cancellation.check()
        self.startup = 0.0
        if self.active:
            current, p, port = self.active
            if current == mode and p.poll() is None:
                return port
        if mode == "draft" and not (self.draft and self.draft.is_file()):
            raise RuntimeError("Missing draft model")
        started = time.monotonic()
        # Only switch at a request boundary, while holding the generation lock.
        self.close()
        with socket.socket() as sock:
            sock.bind((HOST, 0))
            port = sock.getsockname()[1]
        cmd = self.command.copy()
        cmd[cmd.index("--port")+1] = str(port)
        cmd.extend(OPTIONS[mode])
        if mode == "draft":
            cmd.extend(["-md", str(self.draft)])
            if "-t" in cmd:
                cmd.extend(["-td", cmd[cmd.index("-t")+1]])
            if "--device" in cmd and cmd[cmd.index("--device")+1] == "none":
                cmd.extend(["-ngld", "0"])
        start = self.cancellation.start if self.cancellation is not None else subprocess.Popen
        p = start(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.active = mode, p, port
        deadline = time.monotonic()+75
        while time.monotonic() < deadline and p.poll() is None:
            conn = http.client.HTTPConnection(HOST, port, timeout=1)
            try:
                conn.request("GET", "/health")
                if conn.getresponse().status == 200 and p.poll() is None:
                    self.startup = time.monotonic() - started
                    if mode == "base":
                        self.base_startup = self.startup
                    return port
            except (OSError, http.client.HTTPException):
                pass
            finally:
                conn.close()
            time.sleep(.2)
        self.close()
        if self.cancellation is not None:
            self.cancellation.check()
        raise RuntimeError(f"{mode} worker failed to start")

    def request(self, mode, method, path, body):
        if time.monotonic() < self.failed_until.get(mode, 0):
            mode = "base"
        try:
            port = self.get(mode)
            conn = http.client.HTTPConnection(HOST, port, timeout=300)
            try:
                conn.request(method, path, body, {"Content-Type":"application/json",
                                                "Accept-Encoding":"gzip" if method=="GET" else "identity"})
                response = conn.getresponse()
            except Exception:
                conn.close()
                raise
            return mode, conn, response
        except (OSError, RuntimeError, http.client.HTTPException):
            if mode == "base":
                raise
            self.close()
            self.failed_until[mode] = time.monotonic()+60
            print(f"{mode} unavailable, retrying with base", file=sys.stderr, flush=True)
            return self.request("base", method, path, body)


class Gateway(ThreadingHTTPServer):
    daemon_threads = False
    def __init__(self, port, profile, command, draft, *, cancellation=None):
        super().__init__((HOST, port), Handler)
        self.policy = Policy(profile, bool(draft))
        self.workers = Workers(command, draft, cancellation=cancellation)
        self.gate = threading.Lock()

    def server_close(self):
        super().server_close()
        self.workers.close()


class Handler(BaseHTTPRequestHandler):
    # Close-delimited responses preserve event streaming without forwarding chunk framing.
    protocol_version = "HTTP/1.0"
    timeout = 60

    def log_message(self, *args):
        pass

    def reply(self, status, data):
        payload = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def handle_request(self):
        port = self.server.server_port
        hosts = (f"localhost:{port}", f"{HOST}:{port}")
        origin = self.headers.get("Origin")
        if self.headers.get("Host","").lower() not in hosts or (origin and origin not in ["http://"+h for h in hosts]):
            return self.reply(403, {"error":"Use the local server address"})
        path = self.path.partition("?")[0].rstrip("/") or "/"
        if not self.path.startswith("/") or self.path.startswith("//"):
            return self.reply(400, {"error":"Invalid path"})
        if path == "/adaptive/status" and self.command == "GET":
            active = self.server.workers.active
            current = active[0] if active and active[1].poll() is None else None
            return self.reply(200, {"model":"whiteline-local", "metrics":self.server.policy.data,
                "next":{k:self.server.policy.choose(k, current, base_startup=self.server.workers.base_startup)
                        for k in ("chat","code","edit")},
                "workers":[current] if current else []})
        if self.command == "GET" and path in ("/health","/v1/health"):
            return self.reply(200, {"status":"ok"})
        body = None
        task = None
        if self.command == "POST":
            if path not in POST:
                return self.reply(404, {"error":"Unsupported endpoint"})
            if self.headers.get('Transfer-Encoding'):
                return self.reply(400, {"error":"Send JSON with Content-Length"})
            try:
                length = int(self.headers.get("Content-Length","0"))
                if length < 1 or length > 16*1024*1024:
                    raise ValueError()
                body = self.rfile.read(length)
                payload = json.loads(body)
                if not isinstance(payload, dict):
                    raise ValueError()
            except (ValueError, RecursionError):
                return self.reply(400, {"error":"Expected a JSON object up to 16 MiB"})
            if path in GENERATE:
                task = classify(payload)
        with self.server.gate:
            active = self.server.workers.active
            current = active[0] if active and active[1].poll() is None else None
            mode = current or "base"
            if task:
                limit = next((payload[k] for k in ("max_completion_tokens", "max_tokens",
                              "n_predict", "max_output_tokens") if k in payload), None)
                mode = self.server.policy.choose(task, current, limit, self.server.workers.base_startup)
            requested_mode = mode
            started = time.monotonic()
            try:
                mode, conn, upstream = self.server.workers.request(mode, self.command, self.path, body)
            except (OSError, RuntimeError, http.client.HTTPException) as exc:
                return self.reply(503, {"error":str(exc)})
            try:
                self.send_response(upstream.status)
                for key in ("Content-Type","Cache-Control","Location"):
                    if upstream.getheader(key):
                        self.send_header(key, upstream.getheader(key))
                self.send_header("Connection","close")
                self.send_header("X-Optimizer-Mode", mode)
                if task:
                    self.send_header("X-Optimizer-Task",task)
                self.end_headers()
                timing = None
                if "text/event-stream" in upstream.getheader("Content-Type",""):
                    for line in iter(upstream.readline, b""):
                        self.wfile.write(line)
                        if line.startswith(b"data:") and b'"timings"' in line:
                            timing = get_timing(line[5:]) or timing
                else:
                    data = upstream.read()
                    if upstream.getheader("Content-Encoding") == "gzip":
                        data = gzip.decompress(data)
                    self.wfile.write(data)
                    if task:
                        timing = get_timing(data)
                if task and upstream.status == 200 and timing and requested_mode == mode:
                    self.server.policy.observe(task, mode, timing, self.server.workers.startup,
                                               time.monotonic() - started)
                    print(f"{task} / {mode}: {timing.get('predicted_per_second',0):.2f} t/s, "
                          f"accepted {timing.get('draft_n_accepted',0)}/{timing.get('draft_n',0)}", file=sys.stderr, flush=True)
            except (OSError, http.client.HTTPException):
                # Never replay a partially delivered response.
                self.close_connection = True
            finally:
                conn.close()

    def do_GET(self):
        self.handle_request()

    do_POST = do_GET


def get_timing(data):
    try:
        obj = json.loads(data)
        if isinstance(obj, dict) and isinstance(obj.get("timings"), dict):
            return obj["timings"]
    except ValueError:
        pass
    return None


def serve(command, draft, profile, port):
    if os.name == "nt":
        supervise_children()
    else:
        signal.signal(signal.SIGTERM, signal.default_int_handler)
    with Gateway(port, profile, command, draft) as api:
        api.workers.get("base")
        print(f"Ready http://{HOST}:{port}/v1   Ctrl+C to stop", flush=True)
        try:
            api.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0
