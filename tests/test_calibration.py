import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from whiteline import calibration as c


class CalibrationTests(unittest.TestCase):
    def test_candidates(self):
        configs = c.candidates({"logical_cpus": 8}, [{"id": "Vulkan0"}], [4, 8, 8])
        self.assertEqual(len(configs), 3)
        self.assertEqual(configs[-1]["gpu_layers"], 99)
        with self.assertRaises(ValueError):
            c.candidates({"logical_cpus": 4}, [], [8])

    def test_measure(self):
        from subprocess import CompletedProcess
        row = dict(n_gen=32, n_prompt=0, n_threads=4, n_gpu_layers=0,
                   samples_ts=[7.0, 9.0], build_commit="test")
        config = c.candidates({"logical_cpus": 4}, [], [4])[0]
        with patch.object(c.subprocess, "run", return_value=CompletedProcess([], 0, json.dumps(row), "")):
            self.assertEqual(c.measure("bench", "model", config, 32, 2)["mean_tps"], 8)
        row["n_threads"] = 8
        with patch.object(c.subprocess, "run", return_value=CompletedProcess([], 0, json.dumps(row), "")):
            with self.assertRaises(ValueError):
                c.measure("bench", "model", config, 32, 2)

    def test_profile_selection_and_invalidation(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp)/"model.gguf"
            model.write_bytes(b"one")
            ident = {"schema": 1, "model": c.stamp(model), "devices": []}
            selected = {"device": "none", "gpu_layers": 0, "threads": 4, "flash": "on"}
            path = c.profile_path(ident, tmp)
            path.parent.mkdir()
            path.write_text(json.dumps({"schema": 1, "identity": ident, "selected": selected}))
            with patch.object(c, "identity", return_value=ident):
                self.assertEqual(c.load_profile(model, directory=tmp), selected)
            model.write_bytes(b"changed")
            changed = dict(ident, model=c.stamp(model))
            with patch.object(c, "identity", return_value=changed):
                self.assertIsNone(c.load_profile(model, directory=tmp))

    def test_failed_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/"bench"
            exe.touch()
            ident = {"schema": 1, "host": {"logical_cpus": 8}, "devices": []}
            def measure(bench, model, config, tokens, repetitions):
                if config["threads"] == 4:
                    raise ValueError("unsupported")
                return {"config": config, "mean_tps": 9, "samples_tps": [9]}
            with patch.object(c, "identity", return_value=ident), \
                 patch.object(c, "locate_bench", return_value=str(exe)), \
                 patch.object(c, "measure", side_effect=measure):
                path, result = c.optimize("model", threads=[4, 8], directory=tmp, progress=lambda _: None)
            self.assertTrue(path.exists())
            self.assertEqual(result["selected"]["threads"], 8)
            self.assertEqual(len(result["failures"]), 1)


if __name__ == "__main__":
    unittest.main()

