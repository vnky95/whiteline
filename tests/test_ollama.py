import io
import json
import unittest
from unittest.mock import patch

from whiteline import desktop
from whiteline.ollama import OllamaProvider


class OllamaProviderTests(unittest.TestCase):
    @patch("whiteline.ollama.urlopen")
    def test_list_models_reads_ollama_tags(self, urlopen):
        urlopen.return_value = io.BytesIO(json.dumps({"models": [
            {"name": "qwen3:latest", "size": 1234, "modified_at": "today"},
        ]}).encode())
        provider = OllamaProvider()
        self.assertEqual(provider.list_models(), [
            {"name": "qwen3:latest", "size_bytes": 1234, "modified_at": "today"},
        ])
        self.assertTrue(urlopen.call_args.args[0].full_url.endswith("/api/tags"))

    @patch("whiteline.ollama.monotonic", side_effect=[10.0, 11.0, 12.0])
    @patch("whiteline.ollama.urlopen")
    def test_measure_uses_chat_stream_timing_fields(self, urlopen, _monotonic):
        events = [
            {"message": {"role": "assistant", "content": "Hello"}, "done": False},
            {"message": {"role": "assistant", "content": ""}, "done": True,
             "prompt_eval_count": 5, "prompt_eval_duration": 500_000_000,
             "eval_count": 8, "eval_duration": 2_000_000_000,
             "load_duration": 250_000_000},
        ]
        body = b"".join(json.dumps(event).encode() + b"\n" for event in events)
        urlopen.return_value = io.BytesIO(body)
        sample = OllamaProvider().measure("qwen3:latest", "Hi", context=2048, tokens=8)
        self.assertEqual(sample["completion_tokens"], 8)
        self.assertEqual(sample["prompt_tokens"], 5)
        self.assertEqual(sample["decode_tps"], 4.0)
        self.assertEqual(sample["prompt_eval_tps"], 10.0)
        self.assertEqual(sample["model_load_s"], 0.25)
        self.assertGreater(sample["total_s"], 0)
        self.assertTrue(urlopen.call_args.args[0].full_url.endswith("/api/chat"))

    @patch("whiteline.ollama.urlopen")
    def test_measure_accepts_reasoning_only_thinking_chunks(self, urlopen):
        events = [
            {"message": {"role": "assistant", "thinking": "Let me reason."}, "done": False},
            {"message": {"role": "assistant", "content": ""}, "done": True,
             "eval_count": 18, "eval_duration": 1_000_000_000},
        ]
        body = b"".join(json.dumps(event).encode() + b"\n" for event in events)
        urlopen.return_value = io.BytesIO(body)
        sample = OllamaProvider().measure("qwen3.5:4b", "Hi", context=4096, tokens=128)
        self.assertEqual(sample["completion_tokens"], 18)
        self.assertEqual(sample["decode_tps"], 18.0)
    def test_benchmark_summarizes_samples_and_reports_progress(self):
        provider = OllamaProvider()
        provider.measure = unittest.mock.Mock(side_effect=[
            {"ttft_s": 1.0, "total_s": 4.0, "decode_tps": 8.0},
            {"ttft_s": 2.0, "total_s": 5.0, "decode_tps": 10.0},
        ])
        progress = []
        report = provider.benchmark("qwen3:latest", context=2048, tokens=8,
                                    repetitions=2, progress=progress.append)
        self.assertEqual(report["median_decode_tps"], 9.0)
        self.assertEqual(report["median_ttft_s"], 1.5)
        self.assertEqual(len(progress), 2)

    def test_benchmark_rejects_invalid_bounds(self):
        with self.assertRaisesRegex(ValueError, "generated tokens"):
            OllamaProvider().benchmark("qwen3:latest", tokens=2)


class DesktopOllamaTests(unittest.TestCase):
    @patch("whiteline.desktop.OllamaProvider")
    def test_prepare_requires_installed_model_and_returns_loopback_endpoint(self, provider_type):
        provider = provider_type.return_value
        provider.list_models.return_value = [{"name": "qwen3:latest"}]
        plan = desktop.prepare_ollama("qwen3:latest", 11434)
        self.assertEqual(plan, {"provider": "ollama", "host": "http://127.0.0.1:11434",
                                "model": "qwen3:latest"})
        provider.check.assert_called_once_with()

    @patch("whiteline.desktop.OllamaProvider")
    def test_prepare_explains_missing_model(self, provider_type):
        provider_type.return_value.list_models.return_value = []
        with self.assertRaisesRegex(ValueError, "ollama pull qwen3:latest"):
            desktop.prepare_ollama("qwen3:latest")

    @patch("whiteline.desktop.OllamaProvider")
    def test_check_reports_server_and_model_count(self, provider_type):
        provider_type.return_value.list_models.return_value = [{"name": "qwen3:latest"}]
        status, detail = desktop.check_ollama("qwen3:latest")
        self.assertEqual(status, "Ollama setup passed")
        self.assertIn("1 installed model", detail)
        self.assertIn("qwen3:latest selected", detail)


if __name__ == "__main__":
    unittest.main()

