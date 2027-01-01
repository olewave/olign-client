"""Offline checks for examples/v1_process.py, on the saved real result, and for examples/align_jsonl.py.

No account, no network:  python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import contextlib
import csv
import importlib.util
import io
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "sample_v1_result.json"
PROCESS = ROOT / "examples" / "v1_process.py"


def textgrid_tiers(text: str) -> dict[str, list[tuple[float, float, str]]]:
    tiers, name = {}, None
    for m in re.finditer(r'name = "([^"]*)"|xmin = ([\d.]+)\s+xmax = ([\d.]+)\s+text = "((?:[^"]|"")*)"', text):
        if m.group(1) is not None:
            name = m.group(1); tiers[name] = []
        else:
            tiers[name].append((float(m.group(2)), float(m.group(3)), m.group(4)))
    return tiers


class ProcessSampleResult(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = json.loads(SAMPLE.read_text())
        cls.tmp = pathlib.Path(tempfile.mkdtemp())
        cls.out = subprocess.run(
            [sys.executable, str(PROCESS), str(SAMPLE), "--csv", str(cls.tmp),
             "--textgrid", str(cls.tmp / "sample.TextGrid")],
            capture_output=True, text=True, check=True).stdout

    def test_summary_names_the_audio_the_phrases_and_the_least_certain_word(self):
        r = self.result["result"]
        self.assertIn(f"{len(r['words'])} spoken", self.out)
        self.assertIn(f"{len(r['phrases'])} phrase(s)", self.out)
        weakest = min(r["words"], key=lambda w: w["score"])["word"]
        self.assertIn(weakest, self.out.split("least certain")[1])

    def test_sample_is_the_public_v1_result(self):
        # what the API returns once a job is done: these fields and nothing else
        self.assertEqual(set(self.result) - {"_versions"},
                         {"job_id", "state", "audio_seconds", "transcript_source", "timestamps", "result"})
        self.assertEqual(set(self.result["result"]), {"words", "pauses", "phrases"})

    def test_csvs_hold_every_word_and_phone(self):
        words = self.result["result"]["words"]
        rows = list(csv.DictReader((self.tmp / "words.csv").read_text().splitlines()))
        self.assertEqual([r["word"] for r in rows], [w["word"] for w in words])
        phones = list(csv.DictReader((self.tmp / "phones.csv").read_text().splitlines()))
        self.assertEqual(len(phones), sum(len(w["phones"]) for w in words))
        pauses = list(csv.DictReader((self.tmp / "pauses.csv").read_text().splitlines()))
        self.assertEqual(len(pauses), len(self.result["result"]["pauses"]))

    def test_textgrid_tiers_cover_the_audio_without_gaps_or_overlaps(self):
        xmax = self.result["audio_seconds"]
        tiers = textgrid_tiers((self.tmp / "sample.TextGrid").read_text())
        self.assertEqual(set(tiers), {"words", "phones", "pauses"})
        for name, iv in tiers.items():
            self.assertAlmostEqual(iv[0][0], 0.0, msg=name)
            self.assertAlmostEqual(iv[-1][1], xmax, msg=name)
            for (_, e1, _), (b2, _, _) in zip(iv, iv[1:]):
                self.assertAlmostEqual(e1, b2, msg=f"{name}: gap or overlap at {e1}")
        labelled = [t for _, _, t in tiers["words"] if t]
        self.assertEqual(labelled, [w["word"] for w in self.result["result"]["words"]])


class AlignJsonl(unittest.TestCase):
    def test_one_line_per_clip_in_order(self):
        sys.path.insert(0, str(ROOT / "src"))
        self.addCleanup(sys.path.remove, str(ROOT / "src"))
        import olign
        spec = importlib.util.spec_from_file_location("align_jsonl", ROOT / "examples" / "align_jsonl.py")
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        calls = []

        class FakeClient:
            def __init__(self, **kw): pass

            def align(self, audio, text, language):
                calls.append((audio.name, language))
                if audio.name == "gone.wav":
                    raise olign.OlignError("no such clip")
                return olign.Result.load(SAMPLE)

        rows = [{"id": "a", "audio": "a.wav", "text": "fruit"}, {"audio": "b.wav", "text": "fruta", "language": "es"},
                {"audio": "c.wav", "text": "\u4f60\u597d"}, {"audio": "d.wav", "text": "hi", "language": "mixed"},
                {"audio": "e.wav", "text": "\u679c\u7269", "language": "ja"}, {"audio": "gone.wav", "text": "hi"}]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(mod, "Client", FakeClient):
            manifest = pathlib.Path(tmp) / "jobs.jsonl"
            manifest.write_text("\n".join(map(json.dumps, rows)) + "\n\n", "utf-8")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                mod.main(manifest)
        got = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual([g["id"] for g in got], ["a", 2, 3, 4, 5, 6])
        self.assertEqual(["words" in g for g in got], [True, True, False, False, True, False])
        self.assertEqual(sorted(calls), [("a.wav", "en"), ("b.wav", "es"), ("e.wav", "ja"), ("gone.wav", "en")])
        word = got[0]["words"][0]
        self.assertEqual(set(word), {"word", "start", "end"})
        self.assertLess(word["start"], word["end"])


if __name__ == "__main__":
    unittest.main()
