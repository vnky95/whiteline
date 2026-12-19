import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from whiteline.gateway import Workers, get_timing
from whiteline.gguf import check_draft, GGUFError
from whiteline.policy import Policy, classify


def string(x):
    b = x.encode()
    return struct.pack("<Q", len(b)) + b


def model(token, pad):
    return (b"GGUF" + struct.pack("<IQQ", 3, 1, 3)
            + string("tokenizer.ggml.model") + struct.pack("<I", 8) + string("bpe")
            + string("tokenizer.ggml.tokens") + struct.pack("<IIQ", 9, 8, 1) + string(token)
            + string("tokenizer.ggml.padding_token_id") + struct.pack("<II", 4, pad))


class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "state.json"
        self.policy = Policy(self.path, True)

    def test_compatibility(self):
        a, b = self.root/"a", self.root/"b"
        a.write_bytes(model("abc", 1))
        b.write_bytes(model("abc", 2))
        check_draft(a, b)
        b.write_bytes(model("xyz", 2))
        with self.assertRaises(GGUFError):
            check_draft(a, b)
        with self.assertRaises(GGUFError):
            check_draft(a, a)

    def test_intents(self):
        self.assertEqual(classify({"prompt":"Explain this Python code"}), "chat")
        self.assertEqual(classify({"prompt":"Write a Python function"}), "code")
        self.assertEqual(classify({"messages":[
            {"role":"assistant", "content":"def foo():\n" + "    print(1)\n"*15},
            {"role":"user", "content":"Rename foo to bar"}]}), "edit")

    def test_without_draft(self):
        p = Policy(self.path, False)
        self.assertEqual(p.choose("code"), "base")
        self.assertEqual(p.choose("edit"), "ngram")

    def test_startup_cost(self):
        p = self.policy
        p.observe("chat","base",dict(predicted_n=128,predicted_per_second=8),0)
        p.observe("code","draft",dict(predicted_n=128,predicted_per_second=10,
                                      draft_n=100,draft_n_accepted=90),4)
        self.assertEqual(p.choose("code","base",100), "base")
        self.assertEqual(p.choose("code","base",500), "draft")
        self.assertEqual(p.choose("code","draft",30), "draft")

    def test_unmeasured_short_requests_reuse_base(self):
        self.assertEqual(self.policy.choose("code", "base", 96), "base")
        self.assertEqual(self.policy.choose("edit", "base", 96), "base")
        self.assertEqual(self.policy.choose("edit", "base", 192), "ngram")

    def test_wall_time_and_reload_cost_affect_both_directions(self):
        p = self.policy
        p.observe("edit", "base", dict(predicted_n=100, predicted_per_second=10), 0, 12)
        p.observe("edit", "ngram", dict(predicted_n=100, predicted_per_second=20,
                                        draft_n=80, draft_n_accepted=72), 3, 14)
        self.assertEqual(p.choose("edit", "base", 100, 5), "base")
        self.assertEqual(p.choose("edit", "ngram", 100, 5), "ngram")
        self.assertEqual(p.choose("edit", "base", 250, 5), "ngram")
        self.assertEqual(p.data["edit"]["last"]["elapsed_s"], 14)

    def test_legacy_profile_accepts_latency_samples(self):
        for stats in self.policy.data.values():
            stats.pop("base_overhead")
            stats.pop("spec_overhead")
        self.path.write_text(json.dumps(self.policy.data), encoding="utf8")
        p = Policy(self.path, True)
        p.observe("code", "base", dict(predicted_n=100, predicted_per_second=10), 0, 12)
        self.assertEqual(p.data["code"]["base_overhead"], 2)

    def test_persistent_fallback(self):
        self.policy.observe("edit","ngram",dict(predicted_n=100,predicted_per_second=9,
                                                draft_n=40,draft_n_accepted=5),2)
        p = Policy(self.path, True)
        for _ in range(3):
            self.assertEqual(p.choose("edit"),"base")
            p.observe("edit","base",dict(predicted_n=50,predicted_per_second=8),0)
        self.assertEqual(p.choose("edit"),"ngram")

    def test_worker_failure_before_response(self):
        workers = Workers([], None)
        with patch.object(workers,"get",side_effect=[RuntimeError("no draft"),1234]), \
             patch("whiteline.gateway.http.client.HTTPConnection") as conn:
            mode, _, _ = workers.request("draft","POST","/completion",b"{}")
            self.assertEqual(mode,"base")
            conn.return_value.request.assert_called_once()
            self.assertIn("draft",workers.failed_until)

    def test_stream_events(self):
        self.assertIsNone(get_timing(b"[DONE]"))
        self.assertIsNone(get_timing(b'{"choices":[]}'))
        self.assertEqual(get_timing(b'{"timings":{"draft_n":5}}'), {"draft_n":5})

