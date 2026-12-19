from contextlib import contextmanager
import json
import unittest
from unittest.mock import patch

from whiteline import benchmark


class Response:
    status = 200

    def __init__(self, events):
        self.lines = iter(
            [b"data: " + json.dumps(event).encode() for event in events]
            + [b"data: [DONE]", b""]
        )

    def getheader(self, key):
        return "draft" if key == "X-Optimizer-Mode" else None

    def readline(self):
        return next(self.lines)


class BenchmarkTests(unittest.TestCase):
    @patch("whiteline.benchmark.monotonic", side_effect=[10, 11, 12, 13, 14])
    @patch("whiteline.benchmark.http.client.HTTPConnection")
    def test_ttft_skips_role_only_event(self, connect, clock):
        conn = connect.return_value
        conn.getresponse.return_value = Response([
            {"choices": [{"delta": {"role": "assistant"}}]},
            {"choices": [{"delta": {"content": "Hello"}}]},
            {"choices": [{"delta": {}, "finish_reason": "stop"}],
             "timings": {"predicted_per_second": 8},
             "usage": {"completion_tokens": 1}},
        ])
        result = benchmark.measure(1234, "Prompt", 96)
        self.assertEqual(result["ttft_s"], 2)
        self.assertEqual(result["total_s"], 4)
        self.assertEqual(result["decode_tps"], 8)
        self.assertEqual(result["mode"], "draft")
        conn.close.assert_called_once()

    @patch("whiteline.benchmark.http.client.HTTPConnection")
    def test_rejects_incomplete_stream(self, connect):
        conn = connect.return_value
        response = Response([])
        response.lines = iter([b'data: {"choices":[{"delta":{"content":"start"}}]}', b""])
        conn.getresponse.return_value = response
        with self.assertRaisesRegex(ValueError, "complete response"):
            benchmark.measure(1234, "Prompt", 96)
        conn.close.assert_called_once()

    @patch("whiteline.benchmark.detect", return_value={"logical_cpus": 16})
    @patch("whiteline.benchmark.llamacpp.command")
    def test_batch_calibration_includes_baseline_and_reverses_order(self, command, detect):
        order = []
        command.side_effect = lambda *args, **kwargs: [str(kwargs["threads_batch"])]

        @contextmanager
        def start(args):
            count = int(args[0])
            order.append(count)
            yield count, 3.0

        def sample(port, prompt, tokens):
            return {"ttft_s": 12.0 if port == 8 else 10.0, "total_s": 14.0, "decode_tps": 8.0}

        with patch.object(benchmark, "server", start), patch.object(benchmark, "measure", sample):
            report = benchmark.calibrate_batch("model.gguf", None, 8, [10], 8192, 16, 2, lambda _: None)

        self.assertEqual(order, [8, 10, 10, 8])
        self.assertEqual(report["baseline_threads_batch"], 8)
        self.assertEqual(report["fastest_threads_batch"], 10)
        self.assertTrue(all(call.kwargs["threads"] == 8 for call in command.call_args_list))



if __name__ == "__main__":
    unittest.main()
