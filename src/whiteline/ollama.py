"""Client for an already-running local Ollama service."""
import json
from statistics import median
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .providers import Provider


PROMPT = "Explain why tomato leaves turn yellow and give practical advice."


class OllamaProvider(Provider):
    """Use Ollama's local HTTP API without managing its daemon or model storage."""

    def __init__(self, host="http://127.0.0.1:11434", timeout=10):
        self.host = host.rstrip("/")
        self.timeout = timeout

    def _request(self, path, payload=None, *, timeout=None):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = Request(self.host + path, data=data, headers=headers)
        try:
            return urlopen(request, timeout=self.timeout if timeout is None else timeout)
        except HTTPError as exc:
            detail = exc.read(512).decode("utf-8", errors="replace")
            raise ValueError(f"Ollama returned HTTP {exc.code}: {detail}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise ValueError(f"Could not reach Ollama at {self.host}: {exc}") from exc

    def check(self):
        with self._request("/api/tags") as response:
            payload = json.load(response)
        models = payload.get("models", [])
        if not isinstance(models, list):
            raise ValueError("Ollama returned an invalid model list")
        return {"ok": True, "host": self.host, "installed_models": len(models)}

    def list_models(self):
        with self._request("/api/tags") as response:
            payload = json.load(response)
        models = payload.get("models", [])
        if not isinstance(models, list):
            raise ValueError("Ollama returned an invalid model list")
        return [{"name": item.get("name") or item.get("model"),
                 "size_bytes": item.get("size"), "modified_at": item.get("modified_at")}
                for item in models if item.get("name") or item.get("model")]

    def measure(self, model, prompt, *, context=4096, tokens=128, cancellation=None):
        payload = {"model": model, "messages": [{"role": "user", "content": prompt}],
                   "stream": True, "options": {"num_ctx": context, "num_predict": tokens,
                                                "temperature": 0}}
        request = Request(self.host + "/api/chat", data=json.dumps(payload).encode("utf-8"),
                          headers={"Content-Type": "application/json", "Accept": "application/x-ndjson"})
        started = monotonic()
        first = None
        final = None
        try:
            with urlopen(request, timeout=max(self.timeout, 180)) as response:
                for line in response:
                    if cancellation is not None:
                        cancellation.check()
                    if not line.strip():
                        continue
                    event = json.loads(line)
                    message = event.get("message") or {}
                    if first is None and (message.get("content") or message.get("thinking")):
                        first = monotonic() - started
                    if event.get("done"):
                        final = event
        except HTTPError as exc:
            detail = exc.read(512).decode("utf-8", errors="replace")
            raise ValueError(f"Ollama chat failed (HTTP {exc.code}): {detail}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise ValueError(f"Ollama chat request failed: {exc}") from exc
        elapsed = monotonic() - started
        if final is None or first is None:
            raise ValueError("Ollama stream ended before a complete response with generated text")
        eval_count = final.get("eval_count")
        eval_duration = final.get("eval_duration")
        speed = (eval_count * 1e9 / eval_duration
                 if isinstance(eval_count, int) and isinstance(eval_duration, (int, float))
                 and eval_duration > 0 else None)
        prompt_count = final.get("prompt_eval_count")
        prompt_duration = final.get("prompt_eval_duration")
        prompt_tps = (prompt_count * 1e9 / prompt_duration
                      if isinstance(prompt_count, int) and isinstance(prompt_duration, (int, float))
                      and prompt_duration > 0 else None)
        return {"ttft_s": first, "total_s": elapsed, "decode_tps": speed,
                "prompt_eval_tps": prompt_tps, "completion_tokens": eval_count,
                "prompt_tokens": prompt_count,
                "model_load_s": (final.get("load_duration", 0) / 1e9
                                 if isinstance(final.get("load_duration"), (int, float)) else None)}

    def benchmark(self, model, *, context=4096, tokens=128, repetitions=2,
                  progress=lambda _: None, cancellation=None):
        if not 512 <= context <= 262144:
            raise ValueError("Context must be between 512 and 262144 tokens")
        if not 8 <= tokens <= 512:
            raise ValueError("Use 8–512 generated tokens")
        if not 1 <= repetitions <= 5:
            raise ValueError("Use 1–5 repetitions")
        samples = []
        for index in range(repetitions):
            if cancellation is not None:
                cancellation.check()
            progress(f"Ollama · {model} · run {index + 1}/{repetitions}")
            samples.append(self.measure(model, PROMPT, context=context, tokens=tokens,
                                            cancellation=cancellation))
            if cancellation is not None:
                cancellation.check()
        speeds = [item["decode_tps"] for item in samples if item["decode_tps"] is not None]
        return {"schema": 1, "provider": "ollama", "host": self.host, "model": model,
                "context": context, "token_limit": tokens, "repetitions": repetitions,
                "samples": samples,
                "median_ttft_s": median(item["ttft_s"] for item in samples),
                "median_total_s": median(item["total_s"] for item in samples),
                "median_decode_tps": median(speeds) if speeds else None}

