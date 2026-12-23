"""Make the music and effects, duck them under the voice, and write out/sound.wav.

    uv run --no-project --with numpy --with scipy python video/sound.py

Everything here is made from sine waves and noise, so there is nothing to license. The beat is the
one voice.py times the scenes to, and each effect is placed on the cue its picture uses.
"""

import json
import subprocess
from pathlib import Path

import numpy as np
from scipy.signal import butter, fftconvolve, sosfilt

OUT = Path(__file__).parent / "out"
RATE = 48_000
MUSIC_DB, EFFECTS_DB, VOICE_DB = -17.0, -17.0, 0.0
DUCK_DB = 5.0  # how far the music drops while someone is speaking
random = np.random.default_rng(7)

plan = json.loads((OUT / "plan.json").read_text(encoding="utf-8"))
scenes = {s["name"]: s for s in plan["scenes"]}
BEAT, LENGTH = plan["beat"], plan["length"]
SIZE = round(LENGTH * RATE)


def cue(name: str, word: str | None = None) -> float:
    return scenes[name]["start"] + (scenes[name]["cues"][word] if word else 0)


def seconds(n: float) -> np.ndarray:
    return np.arange(round(n * RATE)) / RATE


def band(x: np.ndarray, low: float, high: float) -> np.ndarray:
    if low <= 0:
        return sosfilt(butter(2, high, "low", fs=RATE, output="sos"), x)
    return sosfilt(butter(2, [low, high], "band", fs=RATE, output="sos"), x)


def put(track: np.ndarray, sound: np.ndarray, when: float, gain: float, side: float = 0) -> None:
    """Add a mono sound at a time, panned from -1 (left) to 1 (right)."""
    first = round(when * RATE)
    if first < 0:
        sound, first = sound[-first:], 0
    sound = sound[: max(0, SIZE - first)]
    angle = (side + 1) * np.pi / 4
    track[0, first : first + len(sound)] += sound * gain * np.cos(angle) * 1.414
    track[1, first : first + len(sound)] += sound * gain * np.sin(angle) * 1.414


def note(midi: float) -> float:
    return 440 * 2 ** ((midi - 69) / 12)


# ---------- instruments
def pluck(midi: float) -> np.ndarray:
    t, f = seconds(0.55), note(midi)
    tone = np.sin(2 * np.pi * f * t + 1.6 * np.exp(-t * 14) * np.sin(4 * np.pi * f * t))
    return tone * np.exp(-t * 7.5) * np.minimum(1, t * 400)


def bass(midi: float, length: float) -> np.ndarray:
    t, f = seconds(length), note(midi)
    wave = np.tanh(1.7 * (np.sin(2 * np.pi * f * t) + 0.35 * np.sin(4 * np.pi * f * t)))
    return wave * np.minimum(1, t * 120) * np.minimum(1, (length - t) * 30)


def pad(notes: list[int], length: float) -> np.ndarray:
    t = seconds(length)
    wave = sum(
        np.sin(2 * np.pi * note(m) * d * t + random.uniform(0, 6)) * (0.5 if k else 1)
        for m in notes
        for k, d in enumerate((1, 1.004, 0.996, 2.002))
    )
    return wave / len(notes) * np.minimum(1, t * 3) * np.minimum(1, (length - t) * 4)


# ---------- effects
def whoosh(length: float = 0.5, low: float = 300, high: float = 5000) -> np.ndarray:
    t = seconds(length)
    noise = random.standard_normal(len(t))
    u = t / length
    swept = band(noise, low, low * 4) * (1 - u) + band(noise, high / 3, high) * u
    return swept * np.sin(np.pi * u**1.6) ** 2


def thud(f: float = 62) -> np.ndarray:
    t = seconds(0.45)
    body = np.sin(2 * np.pi * (f * t + 2.2 * (1 - np.exp(-t * 40)))) * np.exp(-t * 9)
    return body + band(random.standard_normal(len(t)), 200, 2400) * np.exp(-t * 60) * 0.7


def click() -> np.ndarray:
    t = seconds(0.05)
    return (
        np.sin(2 * np.pi * 2300 * t) + band(random.standard_normal(len(t)), 1500, 9000)
    ) * np.exp(-t * 170)


def blip(midi: float, length: float = 0.18) -> np.ndarray:
    t = seconds(length)
    return np.sin(2 * np.pi * note(midi) * t) * np.exp(-t * 16) * np.minimum(1, t * 600)


def chime(notes: tuple[int, ...]) -> np.ndarray:
    t = seconds(1.1)
    out = np.zeros(len(t))
    for k, m in enumerate(notes):
        late = np.maximum(0, t - k * 0.07)
        ring = np.sin(2 * np.pi * note(m) * late) + 0.3 * np.sin(2 * np.pi * note(m) * 2.76 * late)
        out += np.where(t >= k * 0.07, ring * np.exp(-late * 5) * np.minimum(1, late * 500), 0)
    return out


def shatter() -> np.ndarray:
    out = np.zeros(round(1.1 * RATE))
    for _ in range(46):
        when, length = random.exponential(0.16), random.uniform(0.05, 0.2)
        if when > 0.85:
            continue
        t = seconds(length)
        tone = np.sin(2 * np.pi * random.uniform(1800, 7200) * t) * np.exp(-t * 26)
        first = round(when * RATE)
        out[first : first + len(t)] += tone * random.uniform(0.15, 0.6)
    return out


def power_down() -> np.ndarray:
    t = seconds(0.75)
    return np.sin(2 * np.pi * (330 * t - 190 * t**2)) * np.exp(-t * 3.2) + 0.3 * band(
        random.standard_normal(len(t)), 100, 700
    ) * np.exp(-t * 6)


def music() -> np.ndarray:
    """Slow chords, a soft low note and a few plucks. No drums, so the voice can take its time."""
    track = np.zeros((2, SIZE))
    chords = [
        (45, [57, 60, 64, 67]),
        (41, [57, 60, 65, 69]),
        (48, [55, 60, 64, 67]),
        (43, [55, 59, 62, 67]),
    ]
    # the bank is silent, and so is the music
    hush = (cue("bank", "quiet") - 0.05, cue("bank", "next") - 0.05)
    for n in range(int(LENGTH / BEAT) + 1):
        t, (root, notes) = n * BEAT, chords[n // 4 % 4]
        if hush[0] <= t < hush[1]:
            continue
        if n % 4 == 0:
            put(track, pad(notes, BEAT * 4.6), t, 0.2)
        if n % 2 == 0:
            put(track, bass(root - 12, BEAT * 1.7), t, 0.16)
        for q in range(2):
            if random.random() < 0.55:
                m = notes[(n * 3 + q * 2) % 4] + 12
                put(track, pluck(m), t + q * BEAT / 2, 0.1, (-0.5, 0.5)[q])
    return track


def effects() -> np.ndarray:
    track = np.zeros((2, SIZE))
    put(track, whoosh(0.55), 0.0, 0.6)
    put(track, thud(), 0.5, 0.9)
    put(track, whoosh(0.6), cue("hook", "app") - 0.3, 0.7, 0.4)
    for name in list(scenes)[1:]:
        put(track, whoosh(0.42), cue(name) - 0.24, 0.55, random.uniform(-0.4, 0.4))
    put(track, thud(), cue("why") + 0.3, 0.6)
    put(track, blip(76), cue("why", "back"), 0.35, 0.3)
    for n in range(9):
        put(track, click(), cue("why", "dont") + n * 0.06, 0.22, 0.4)
    put(track, thud(48), cue("why", "gone"), 1.1)
    put(track, shatter(), cue("why", "gone"), 0.55, 0.3)
    put(track, whoosh(0.5, 500, 7000), cue("split", "pays") + 0.05, 0.6, -0.5)
    put(track, thud(70), cue("split", "pays") + 0.95 + 0.06, 0.7, -0.3)
    put(track, thud(84), cue("split", "holds") + 0.13, 0.9, 0.4)
    for n in range(12):
        put(
            track,
            blip(72 + n % 5 * 2 + n // 5 * 2, 0.08),
            cue("wall", "holding") + n * 0.05,
            0.12,
            0.5,
        )
    for n in range(8):
        put(track, thud(95), cue("wall", "stopped") + n * 0.07, 0.35, random.uniform(0.1, 0.8))
    put(track, blip(69), cue("ai", "unclear"), 0.35)
    put(track, blip(64), cue("ai", "unclear") + 0.14, 0.35)
    put(track, whoosh(0.45), cue("ai", "ai") - 0.2, 0.5)
    step = (cue("ai", "passed") - cue("ai", "code")) / 5
    for n in range(5):
        put(track, blip(76 + (0, 2, 4, 7, 9)[n], 0.12), cue("ai", "code") + n * step, 0.32, 0.2)
    put(track, thud(74), cue("ai", "passed") + 0.41, 0.9, 0.3)
    put(track, whoosh(0.45), cue("ai", "failed") - 0.3, 0.55, 0.4)
    put(track, thud(52), cue("ai", "failed") + 0.37, 1.1, 0.3)
    put(track, click(), cue("approve", "approval") - 0.05, 0.7)
    put(track, thud(74), cue("approve", "approval") + 0.19, 0.8, 0.2)
    put(track, thud(66), cue("approve", "two") + 0.12, 0.95, 0.3)
    put(track, power_down(), cue("bank", "quiet"), 0.6)
    for n, m in enumerate((88, 88, 81)):
        put(
            track,
            blip(m, 0.35),
            cue("bank", "looks") + (0, 0.62, 1.24)[n],
            0.3,
            (-0.6, 0.6, -0.6)[n],
        )
    put(track, chime((76, 83)), cue("bank", "went") - 0.05, 0.22, 0.4)
    put(track, whoosh(0.5, 500, 7000), cue("bank", "goes"), 0.5, 0.2)
    put(track, chime((79, 86)), cue("bank", "goes") + 0.5, 0.2, 0.6)
    put(track, thud(46), cue("crash", "crashed"), 1.0)
    put(track, thud(60), cue("crash", "zero"), 1.0)
    put(track, chime((72, 76, 79, 84)), cue("crash", "zero"), 0.3)
    for n in range(15):
        put(
            track,
            blip(74 + n % 5 * 2 + n // 5 * 3, 0.09),
            cue("later", "clear") + 0.2 + n * 0.035,
            0.15,
            0.5,
        )
    put(track, chime((76, 81, 88)), cue("later", "ready"), 0.26, 0.3)
    span = cue("score", "right") - cue("score", "unseen")
    for n in range(26):
        put(track, click(), cue("score", "unseen") + 0.3 + n / 26 * span, 0.16, n / 13 - 1)
    put(track, chime((79, 84)), cue("score", "right") + 0.2, 0.2)
    put(track, thud(44), cue("score", "slipped"), 1.1)
    for n, word in enumerate(("suggests", "checks", "decide")):
        put(track, thud(58 + n * 6), cue("close", word), 1.0)
    put(track, whoosh(0.6), cue("close", "logo") - 0.4, 0.7)
    put(track, thud(50), cue("close", "logo") + 0.08, 1.1)
    put(track, chime((69, 76, 81, 88)), cue("close", "logo") + 0.12, 0.34)
    for row in range(10):
        put(track, blip(67 + row % 5 * 2, 0.12), cue("match", "compares") + row * 0.36, 0.25)
    for n, word in enumerate(("full", "hold", "stop")):
        put(track, thud(74 - n * 8), cue("match", word) + 0.2, 0.6, n * 0.4 - 0.4)
    for n, word in enumerate(("real", "supplier", "amounts")):
        put(track, chime((76 + n * 2,)), cue("limits", word) + 0.5, 0.22, -0.3)
    put(track, thud(70), cue("key", "own") + 0.3, 0.8)
    put(track, thud(50), cue("key", "once") + 0.75, 0.9, -0.3)
    put(track, thud(52), cue("learn", "again") + 0.4, 0.8, 0.3)
    put(track, chime((72, 79)), cue("learn", "nothing"), 0.2)
    return track


def room(track: np.ndarray) -> np.ndarray:
    t = seconds(0.9)
    tail = np.stack([random.standard_normal(len(t)) * np.exp(-t * 7) for _ in range(2)])
    tail = np.stack([band(x, 300, 6000) for x in tail]) / 26
    return track + 0.35 * np.stack(
        [fftconvolve(a, b)[:SIZE] for a, b in zip(track, tail, strict=True)]
    )


def main() -> None:
    voice = np.zeros(SIZE)
    said = np.load(OUT / "voice.npy")[:SIZE]
    voice[: len(said)] = said
    level = np.convolve(np.abs(voice[::480]), np.hanning(45) / np.hanning(45).sum(), "same")
    speaking = np.interp(np.arange(SIZE), np.arange(len(level)) * 480, np.clip(level / 0.03, 0, 1))
    gain = lambda db: 10 ** (db / 20)  # noqa: E731
    tune = room(music())
    tune *= gain(MUSIC_DB) / np.max(np.abs(tune)) * 10 ** (-DUCK_DB * speaking / 20)
    hits = room(effects())
    hits *= gain(EFFECTS_DB) / np.max(np.abs(hits)) * 10 ** (-2.5 * speaking / 20)
    voice *= gain(VOICE_DB) * 0.7 / np.max(np.abs(voice))
    mixed = tune + hits + voice
    fade = np.clip((LENGTH - np.arange(SIZE) / RATE) / 1.2, 0, 1)
    mixed = np.tanh(mixed * fade * 1.05)
    for name, track in (("sound", mixed), ("music_only", tune + hits)):
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(RATE), "-ac", "2", "-i", "-"]
            + (["-af", "loudnorm=I=-15:TP=-1.5:LRA=9"] if name == "sound" else [])
            + ["-ar", str(RATE), str(OUT / f"{name}.wav")],
            input=track.T.astype(np.float32).tobytes(),
            check=True,
        )
    talk = speaking > 0.8
    ratio = 20 * np.log10(np.std(voice[talk]) / np.std((tune + hits)[:, talk]))
    print(f"{LENGTH:.1f}s, voice {ratio:.1f} dB above music and effects while speaking")


if __name__ == "__main__":
    main()
