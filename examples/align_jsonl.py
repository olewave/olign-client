"""Align every clip of a JSONL manifest with the Olign API.

    pip install "olign>=1.4"
    export OLIGN_KEY=...          # https://dashboard.olewave.com
    python examples/align_jsonl.py jobs.jsonl > aligned.jsonl

Each clip is uploaded and billed as one recording. Four run at a time.

Each input line has "audio" and "text", and may have "id" and "language" (en, es or ja).
A clip without a language is English. An audio path is relative to the manifest.
SurdAI's spxalign reads the same manifest.

    {"id": "clip-1", "audio": "clip-1.wav", "text": "what is better a fruit or hamburger"}

Each output line has "id", "text" and "words". A word has "word", "start" and "end" in seconds.
A clip that can't be aligned has an "error" in place of "words". Olign does not align Chinese,
so a line in another language, or with Chinese characters in English text, gets one.
"""
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from olign import Client, OlignError

HAN = re.compile(r"[\u3400-\u9fff]")


def align(client, root, number, row):
    out = {"id": row.get("id", number), "text": row["text"]}
    language = row.get("language", "auto")
    if language == "auto":
        language = "en"
    if language not in ("en", "es", "ja") or (language != "ja" and HAN.search(row["text"])):
        return {**out, "error": "Olign aligns English, Spanish and Japanese only"}
    try:
        result = client.align(root / row["audio"], row["text"], language=language)
    except (OlignError, OSError) as e:
        return {**out, "error": str(e)}
    return {**out, "words": [{"word": w.word, "start": w.begin, "end": w.end} for w in result.words if w.spoken and not w.annotation]}


def main(manifest):
    manifest = Path(manifest)
    rows = [json.loads(line) for line in manifest.read_text("utf-8-sig").split("\n") if line.strip()]
    client = Client(poll_interval=1.0)
    with ThreadPoolExecutor(4) as pool:
        for out in pool.map(lambda x: align(client, manifest.parent, *x), enumerate(rows, 1)):
            print(json.dumps(out, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
