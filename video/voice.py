"""Join the recordings, find when each word is said, set the pauses and time the pictures.

    uv run --no-project --with numpy --with faster-whisper python video/voice.py

Needs three recordings in out/voice: main.mp3 (the first script), score.mp3 (its score line, said
again after the final test) and calm.mp3 (the slower explanations). Writes out/voice.npy and
out/plan.json.
"""

import difflib
import json
import re
import subprocess
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel
from script import SCENES, captions, cues, plain

OUT = Path(__file__).parent / "out"
RATE = 48_000
# recording -> (speed at the same pitch, the parts of it to use). Main skips its old score line.
RECORDINGS = {
    "main": (0.95, [(0.0, 62.05), (67.42, 99.0)]),
    "score": (0.95, [(0.0, 99.0)]),
    "calm": (0.94, [(0.0, 199.0)]),
}
QUIET_DB, QUIET_SECONDS = -36.0, 0.10
IN_SENTENCE, FULL_STOP = 0.3, 0.62  # longest pause inside a sentence, and the one after it
BEAT = 60 / 76  # every scene starts on a beat
LEAD, GAP = 0.55, 0.55  # quiet before a scene's first word and after its last
LAST_TAIL = 5.0  # long enough to read the closing notes


def load(name: str, speed: float, start: float, end: float) -> np.ndarray:
    """One piece of a recording, at its new speed and brought to a common loudness."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", str(start), "-to", str(end)]
        + ["-i", str(OUT / "voice" / f"{name}.mp3")]
        + [
            "-af",
            f"highpass=f=70,atempo={speed}",
            "-ac",
            "1",
            "-ar",
            str(RATE),
            "-f",
            "f32le",
            "-",
        ],
        capture_output=True,
        check=True,
    ).stdout
    sound = np.frombuffer(raw, np.float32).copy()
    loud = np.abs(sound) > 0.02
    return sound * (0.11 / np.sqrt(np.mean(sound[loud] ** 2)))


def quiet_stretches(sound: np.ndarray) -> list[tuple[float, float]]:
    step = RATE // 100
    level = np.sqrt(np.mean(sound[: len(sound) // step * step].reshape(-1, step) ** 2, axis=1))
    quiet = np.append(20 * np.log10(level + 1e-9) < QUIET_DB, False)
    found, start = [], None
    for n, q in enumerate(quiet):
        if q and start is None:
            start = n
        elif not q and start is not None:
            if (n - start) / 100 >= QUIET_SECONDS:
                found.append((start / 100, n / 100))
            start = None
    return found


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z]+|\d+", text.lower().replace(",", "").replace("'", ""))


def word_starts(sound: np.ndarray, words: list[str]) -> list[float]:
    """When each word of the script starts, by matching it to what a recogniser heard."""
    small = np.interp(np.arange(0, len(sound), 3), np.arange(len(sound)), sound).astype(np.float32)
    model = WhisperModel("small.en", device="cpu", compute_type="int8", cpu_threads=8)
    segments, _ = model.transcribe(small, word_timestamps=True, beam_size=5)
    heard = [(t, w.start, w.end) for s in segments for w in s.words or [] for t in tokens(w.word)]
    script = [(t, n) for n, w in enumerate(words) for t in tokens(w)]
    starts: dict[int, float] = {}
    match = difflib.SequenceMatcher(None, [h[0] for h in heard], [s[0] for s in script], False)
    for a, b, size in match.get_matching_blocks():
        for k in range(size):
            starts.setdefault(script[b + k][1], heard[a + k][1])
        if b + size < len(script) and a + size < len(heard):  # heard differently, e.g. a name
            starts.setdefault(script[b + size][1], heard[a + size][1])
    missing = [w for n, w in enumerate(words) if n not in starts]
    if missing:
        print("placed between their neighbours:", missing)
    known = sorted(starts)
    times = list(np.interp(range(len(words)), known, [starts[k] for k in known]))
    quiet = quiet_stretches(sound)
    for n, t in enumerate(times):  # the recogniser often starts a word inside the pause before it
        for a, b in quiet:
            if a - 0.05 <= t < b:
                times[n] = b
    return times


def main() -> None:
    heard = {}
    for key, (speed, cuts) in RECORDINGS.items():
        sound = np.concatenate([load(key, speed, *cut) for cut in cuts])
        words = [w for _, used, text in SCENES if used == key for w in plain(text).split()]
        heard[key] = (sound, words, word_starts(sound, words), quiet_stretches(sound))
    pieces, scenes, clock = [], [], 0.0
    reached = dict.fromkeys(RECORDINGS, 0)  # how many words of each recording are used so far
    for name, key, text in SCENES:
        sound, words, starts, quiet = heard[key]
        first = reached[key]
        said = plain(text).split()
        # from where the sound really starts: the recogniser can mark a word a little late
        heard_from = [b for _, b in quiet if starts[first] - 0.3 < b <= starts[first]]
        begin = max((heard_from or [starts[first]])[-1] - 0.03, 0)
        after = first + len(said)
        limit = starts[after] - 0.12 if after < len(words) else len(sound) / RATE
        end = (
            max([a for a, b in quiet if a < limit and b >= limit - 0.15] or [limit]) + 0.16
        )  # let the last sound fade
        # keep the speech; long pauses are cut to size and short full stops are given more room
        spans, at, rest = [], begin, []
        for a, b in quiet:
            if a <= begin or b >= end:
                continue
            ended = max(n for n in range(first, after) if starts[n] < a)
            # a short silence inside a word ("on-ce") is not the pause after it
            between = ended + 1 < after and abs(starts[ended + 1] - b) < 0.2
            keep = FULL_STOP if between and words[ended][-1] in ".:" else IN_SENTENCE
            if b - a > keep or keep == FULL_STOP:
                kept = min(b - a, keep)
                spans.append((at, a + kept / 2))
                rest.append(keep - kept)
                at = b - kept / 2
        spans.append((at, end))
        rest.append(0.0)
        speech, moved, offset = [], [], LEAD
        for (a, b), more in zip(spans, rest, strict=True):
            part = sound[round(a * RATE) : round(b * RATE)].copy()
            fade = np.linspace(0, 1, 240)
            part[:240] *= fade
            part[-240:] *= fade[::-1]
            speech.append(part)
            moved.append((a, b, offset - a))
            speech.append(np.zeros(round(more * RATE), np.float32))
            offset += len(part) / RATE + len(speech[-1]) / RATE

        def new(t: float, moved: list = moved) -> float:  # type: ignore[type-arg]
            return round(next((t + d for a, b, d in moved if t <= b), t + moved[-1][2]), 3)

        last = name == SCENES[-1][0]
        length = offset + (LAST_TAIL if last else GAP)
        length = np.ceil((clock + length) / BEAT - 0.12) * BEAT - clock
        at_word = [new(starts[n]) for n in range(first, after)]
        lines, n = [], 0
        for line in captions(text):
            count = len(line.split())
            until = at_word[n + count] if n + count < len(said) else offset
            lines.append({"from": at_word[n], "to": round(until, 3), "text": line})
            n += count
        scenes.append(
            {
                "name": name,
                "start": round(clock, 4),
                "length": round(length, 4),
                "cues": {k: at_word[i] for k, i in cues(text).items()},
                "captions": lines,
            }
        )
        block = np.zeros(round((clock + length) * RATE) - round(clock * RATE), np.float32)
        joined = np.concatenate(speech)[: len(block) - round(LEAD * RATE)]
        block[round(LEAD * RATE) :][: len(joined)] = joined
        pieces.append(block)
        clock += length
        reached[key] = after
        print(f"{name:8} {scenes[-1]['start']:6.2f} {length:5.2f}s  {scenes[-1]['cues']}")
    voice = np.concatenate(pieces)
    np.save(OUT / "voice.npy", voice)
    plan = {"length": round(clock, 3), "beat": BEAT, "scenes": scenes}
    (OUT / "plan.json").write_text(json.dumps(plan, indent=1), encoding="utf-8")
    print(f"total {clock:.1f}s")


if __name__ == "__main__":
    main()
