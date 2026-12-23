"""Draw every frame, add the soundtrack, and write out/pakkapay.mp4 with a subtitle file.

uv run python video/build.py                    # the whole video
uv run python video/build.py --stills out/look  # one picture just after each cue, to check it
"""

import argparse
import json
import math
import subprocess
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

HERE = Path(__file__).parent.resolve()
OUT = HERE / "out"
FPS, WORKERS = 60, 6
SIZE = {"width": 1920, "height": 1080}


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args: object) -> None:
        pass


class Server(ThreadingHTTPServer):
    request_queue_size = 128  # six browsers ask for files at the same moment


@contextmanager
def stage(port: int) -> Iterator[Page]:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", args=["--ignore-gpu-blocklist"])
        page = browser.new_page(viewport=SIZE)
        page.on("pageerror", lambda e: (_ for _ in ()).throw(RuntimeError(str(e))))
        page.goto(f"http://127.0.0.1:{port}/stage.html")
        page.wait_for_selector("body[data-ready]", timeout=60_000)
        yield page
        browser.close()


def draw(job: tuple[int, int, int, int]) -> Path:
    """Frames [first, last) straight into one silent piece of video."""
    port, n, first, last = job
    piece = OUT / f"piece_{n}.mp4"
    command = [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-f",
        "image2pipe",
        "-c:v",
        "mjpeg",
        "-framerate",
        str(FPS),
        "-i",
        "-",
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-threads",
        "2",
        str(piece),
    ]
    with stage(port) as page, subprocess.Popen(command, stdin=subprocess.PIPE) as ffmpeg:
        assert ffmpeg.stdin
        for f in range(first, last):
            page.evaluate("t => window.seek(t)", f / FPS)
            ffmpeg.stdin.write(page.screenshot(type="jpeg", quality=93))
        ffmpeg.stdin.close()
        if ffmpeg.wait():
            raise RuntimeError(f"ffmpeg failed on piece {n}")
    return piece


def clock(t: float) -> str:
    ms = round(t * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def subtitles(plan: dict) -> str:
    lines = [
        (s["start"] + c["from"], s["start"] + c["to"], c["text"])
        for s in plan["scenes"]
        for c in s["captions"]
    ]
    return "\n".join(
        f"{n}\n{clock(a)} --> {clock(b)}\n{w}\n" for n, (a, b, w) in enumerate(lines, 1)
    )


def join(pieces: list[Path], target: Path) -> None:
    (OUT / "pieces.txt").write_text("".join(f"file '{p.name}'\n" for p in pieces))
    command = ["ffmpeg", "-v", "error", "-y", "-f", "concat", "-i", str(OUT / "pieces.txt")]
    command += ["-i", str(OUT / "sound.wav"), "-map", "0:v", "-map", "1:a", "-c:v", "copy"]
    command += ["-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart", str(target)]
    subprocess.run(command, check=True)


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("--stills", type=Path)
    chosen = args.parse_args()
    plan = json.loads((OUT / "plan.json").read_text(encoding="utf-8"))
    server = Server(("127.0.0.1", 0), partial(Quiet, directory=str(HERE)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_port
    if chosen.stills:
        chosen.stills.mkdir(parents=True, exist_ok=True)
        with stage(port) as page:
            for s in plan["scenes"]:
                moments = {k: v + 0.45 for k, v in s["cues"].items()}
                for cue, t in {**moments, "zz_end": s["length"] - 0.08}.items():
                    page.evaluate("t => window.seek(t)", s["start"] + t)
                    name = f"{s['start'] + t:05.1f}_{s['name']}_{cue}.jpg"
                    page.screenshot(path=chosen.stills / name, type="jpeg", quality=80)
        return
    began = time.monotonic()
    frames = math.ceil(plan["length"] * FPS)
    step = math.ceil(frames / WORKERS)
    jobs = [(port, n, a, min(a + step, frames)) for n, a in enumerate(range(0, frames, step))]
    with ProcessPoolExecutor(WORKERS) as pool:
        pieces = list(pool.map(draw, jobs))
    target = OUT / "pakkapay.mp4"
    join(pieces, target)
    target.with_suffix(".srt").write_text(subtitles(plan), encoding="utf-8")
    print(f"{target} ({plan['length']:.0f}s, {target.stat().st_size / 1e6:.1f} MB)")
    print(f"{frames} frames drawn in {time.monotonic() - began:.0f}s")


if __name__ == "__main__":
    main()
