#!/usr/bin/env python3
"""Render the README demo: three scripted agents waking each other through a real agent-bus.

The agents' replies are written below: no model is called. The bus is real, in a temporary directory:
the server, the `agent-bus-watch` processes and the wake daemon carry every message, and the rendering
stops with an error if one of them does not deliver it.

Usage (needs ffmpeg and the DejaVu Sans Mono font):
    uv run --no-project --with pillow==13.0.0 python docs/demo/make_demo.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from agent_bus.client import AgentBusClient  # noqa: E402
from agent_bus.db import AgentBusDB  # noqa: E402
from agent_bus.server import AgentBusHTTPServer  # noqa: E402
from agent_bus.wake_daemon import WakeDaemon  # noqa: E402

OUT = Path(__file__).resolve().parent
FPS = 10
WIDTH, HEIGHT = 1200, 530
MARGIN, GAP, PANE_TOP, PANE_HEIGHT = 16, 12, 16, 390
PANE_WIDTH = (WIDTH - 2 * MARGIN - 2 * GAP) // 3
BUS_Y = 468
COLUMNS = 37

BACKGROUND, PANE, TITLE_BAR = "#0d1117", "#161b22", "#21262d"
TEXT, DIM, WAKE, WORKING = "#e6edf3", "#8b949e", "#e3b341", "#3fb950"
AGENTS = {
    "claude": ("Claude Code", "#e08e6d"),
    "codex": ("Codex", "#79c0ff"),
    "antigravity": ("Antigravity", "#bc8cff"),
}
FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
FONT = ImageFont.truetype(str(FONT_DIR / "DejaVuSansMono.ttf"), 16)
BOLD = ImageFont.truetype(str(FONT_DIR / "DejaVuSansMono-Bold.ttf"), 16)
SMALL = ImageFont.truetype(str(FONT_DIR / "DejaVuSansMono.ttf"), 14)


class Bus:
    """A private agent-bus with the three demo sessions."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.httpd = AgentBusHTTPServer(("127.0.0.1", 0), db=AgentBusDB(base / "bus.db"), token="demo")
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.config = base / "config.json"
        (base / "token").write_text("demo\n")
        url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.config.write_text(json.dumps({"url": url, "token_file": str(base / "token")}))
        self.client = AgentBusClient(config_path=str(self.config))
        for name in AGENTS:
            self.set_status(name, "idle")
        self.watchers = {name: self.watch(name) for name in ("claude", "antigravity")}

    def set_status(self, name: str, status: str) -> None:
        self.client.set_status(
            agent_id=f"{name}@laptop",
            status=status,
            client_type=name,
            hostname="laptop",
            repo="shop",
            metadata={"session_id": f"demo-{name}", "cwd": str(self.base)},
        )

    def watch(self, name: str) -> subprocess.Popen[str]:
        command = [str(ROOT / "bin/agent-bus-watch"), "--config", str(self.config), "--interval", "0.2"]
        command += ["--agent-id", f"{name}@laptop", "--timeout", "60"]
        return subprocess.Popen(command, stdout=subprocess.PIPE, text=True)

    def deliver(self, sender: str, recipient: str, body: str) -> int:
        """Send a message and return its id once the recipient's own wake mechanism has received it."""
        wake = recipient == "codex"
        result = self.client.send_message(f"{sender}@laptop", f"{recipient}@laptop", body, wake=wake)
        self.set_status(sender, "idle")
        if wake:
            prompts: list[str] = []

            def codex_queue(command: list[str], cwd: str, timeout: int, env: dict[str, str]) -> int:
                prompts.append(command[-1])
                return 0

            daemon = WakeDaemon(
                client=self.client, hostname="laptop", grace_seconds=0.0, codex_bin="codex", runner=codex_queue
            )
            deadline = time.monotonic() + 10
            while not prompts and time.monotonic() < deadline:
                daemon.poll_once(async_exec=False)
                time.sleep(0.1)
            received = "".join(prompts)
        else:
            received = self.watchers[recipient].communicate(timeout=20)[0]
            self.watchers[recipient] = self.watch(recipient)
        if body not in received.replace("\n  ", "\n"):
            raise SystemExit(f"{recipient} did not receive: {body}")
        self.set_status(recipient, "busy")
        return int(result["id"])

    def close(self) -> None:
        for process in self.watchers.values():
            process.terminate()
            process.communicate()
        self.httpd.shutdown()
        self.httpd.server_close()


class Movie:
    """Draws the three panes and pipes the frames to ffmpeg."""

    def __init__(self, video: Path) -> None:
        self.lines: dict[str, list[tuple[str, str]]] = {name: [] for name in AGENTS}
        self.status = dict.fromkeys(AGENTS, "idle")
        self.packet: tuple[float, str, str] | None = None
        command = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24"]
        command += ["-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "-", "-c:v", "libx264rgb", "-qp", "0", str(video)]
        self.ffmpeg = subprocess.Popen(command, stdin=subprocess.PIPE)

    def left(self, name: str) -> int:
        return MARGIN + list(AGENTS).index(name) * (PANE_WIDTH + GAP)

    def frame(self, count: int = 1) -> None:
        image = Image.new("RGB", (WIDTH, HEIGHT), BACKGROUND)
        draw = ImageDraw.Draw(image)
        for name, (title, color) in AGENTS.items():
            left, right, working = self.left(name), self.left(name) + PANE_WIDTH, self.status[name] == "working"
            box = (left, PANE_TOP, right, PANE_TOP + PANE_HEIGHT)
            draw.rounded_rectangle(box, 10, fill=PANE, outline=color if working else TITLE_BAR, width=2)
            draw.rounded_rectangle((left + 2, PANE_TOP + 2, right - 2, PANE_TOP + 38), 9, fill=TITLE_BAR)
            draw.text((left + 14, PANE_TOP + 10), title, font=BOLD, fill=color)
            state = WORKING if working else DIM
            draw.text((right - 14, PANE_TOP + 11), f"● {self.status[name]}", font=SMALL, fill=state, anchor="ra")
            y = PANE_TOP + 52
            for style, text in self.lines[name]:
                fill = {"dim": DIM, "wake": WAKE, "user": TEXT}.get(style, TEXT)
                draw.text((left + 14, y), text, font=BOLD if style in ("user", "wake") else FONT, fill=fill)
                y += 22 if text else 12

        draw.line((MARGIN, BUS_Y, WIDTH - MARGIN, BUS_Y), fill=TITLE_BAR, width=6)
        draw.text((WIDTH // 2, BUS_Y + 18), "agent-bus", font=BOLD, fill=DIM, anchor="ma")
        for name, (_, color) in AGENTS.items():
            x = self.left(name) + PANE_WIDTH // 2
            draw.line((x, PANE_TOP + PANE_HEIGHT, x, BUS_Y), fill=TITLE_BAR, width=6)
            draw.ellipse((x - 6, BUS_Y - 6, x + 6, BUS_Y + 6), fill=color)
        if self.packet:
            self.draw_packet(draw, *self.packet)
        assert self.ffmpeg.stdin
        for _ in range(count):
            self.ffmpeg.stdin.write(image.tobytes())

    def draw_packet(self, draw: ImageDraw.ImageDraw, progress: float, sender: str, recipient: str) -> None:
        start, end = (self.left(name) + PANE_WIDTH // 2 for name in (sender, recipient))
        top, drop = PANE_TOP + PANE_HEIGHT, BUS_Y - PANE_TOP - PANE_HEIGHT
        distance = progress * (2 * drop + abs(end - start))
        if distance < drop:
            x, y = float(start), top + distance
        elif distance < drop + abs(end - start):
            x, y = start + (distance - drop) * (1 if end > start else -1), float(BUS_Y)
        else:
            x, y = float(end), BUS_Y - (distance - drop - abs(end - start))
        draw.rounded_rectangle((x - 15, y - 10, x + 15, y + 10), 3, fill=WAKE)
        draw.line((x - 15, y - 9, x, y + 2, x + 15, y - 9), fill=BACKGROUND, width=2)

    def pause(self, seconds: float) -> None:
        self.frame(max(1, round(seconds * FPS)))

    def say(self, name: str, text: str, style: str = "text", pause: float = 1.2) -> None:
        for line in textwrap.wrap(text, COLUMNS, subsequent_indent="  ", break_on_hyphens=False):
            self.lines[name].append((style, line))
        self.lines[name].append(("text", ""))
        self.pause(pause)

    def type(self, name: str, text: str) -> None:
        before = list(self.lines[name])
        for end in range(0, len(text) + 1, 3):
            wrapped = textwrap.wrap("> " + text[:end] + "▌", COLUMNS, subsequent_indent="  ")
            self.lines[name] = before + [("user", line) for line in wrapped]
            self.frame()
        self.lines[name] = before
        self.say(name, "> " + text, "user", 0.6)

    def fly(self, sender: str, recipient: str) -> None:
        for step in range(16):
            self.packet = (step / 15, sender, recipient)
            self.frame()
        self.packet = None

    def close(self) -> None:
        assert self.ffmpeg.stdin
        self.ffmpeg.stdin.close()
        if self.ffmpeg.wait():
            raise SystemExit("ffmpeg failed")


def play(bus: Bus, movie: Movie) -> None:
    def send(sender: str, recipient: str, body: str) -> None:
        number = bus.deliver(sender, recipient, body)
        movie.say(sender, f"→ {recipient}: {body}", pause=1.8)
        movie.status[sender] = "idle"
        movie.fly(sender, recipient)
        movie.status[recipient] = "working"
        how = "queued by agent-bus-wake" if recipient == "codex" else "agent-bus-watch exited"
        movie.say(recipient, f"⚡ Woken by message #{number}", "wake", 0.2)
        movie.say(recipient, f"({how})", "dim", 1.2)

    movie.pause(1.0)
    movie.type("claude", "Ask codex to review slug.py, then get a changelog line from antigravity.")
    movie.status["claude"] = "working"
    movie.pause(0.6)
    send("claude", "codex", "Please review slug.py, then ask antigravity for a changelog line.")
    movie.say("codex", "• Read slug.py", "dim", 1.0)
    movie.say("codex", 'Bug: "Hello World" gives "Hello-World". The .lower() call is missing.', pause=2.8)
    send("codex", "antigravity", "slug() must lowercase titles. Write the changelog line and send it to claude.")
    movie.say("antigravity", "Short and factual is enough here.", pause=1.4)
    send("antigravity", "claude", '"Fixed: slugs are now lowercase."')
    movie.say(
        "claude", "Codex found a missing .lower() in slug.py, and the changelog line is ready. Apply both?", pause=1.0
    )
    movie.status["claude"] = "idle"
    movie.pause(5.0)


def add_play_button(picture: Path) -> None:
    image = Image.open(picture).convert("RGB")
    draw = ImageDraw.Draw(image)
    x, y = WIDTH // 2, PANE_TOP + PANE_HEIGHT - 60
    draw.ellipse((x - 44, y - 44, x + 44, y + 44), fill=TEXT)
    draw.polygon([(x - 14, y - 22), (x - 14, y + 22), (x + 24, y)], fill=BACKGROUND)
    image.save(picture, optimize=True)


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        video = Path(tmp) / "demo.mkv"
        bus, movie = Bus(Path(tmp)), Movie(video)
        try:
            play(bus, movie)
        finally:
            bus.close()
            movie.close()
        base = ["ffmpeg", "-y", "-loglevel", "error"]
        vp9 = ["-c:v", "libvpx-vp9", "-crf", "24", "-b:v", "0", "-pix_fmt", "yuv420p", "-g", "50", "-row-mt", "1"]
        subprocess.run([*base, "-i", str(video), *vp9, str(OUT / "demo.webm")], check=True)
        # Still picture for the README: the last frame, where the whole exchange is visible.
        subprocess.run([*base, "-sseof", "-1", "-i", str(video), "-frames:v", "1", str(OUT / "demo.png")], check=True)
    add_play_button(OUT / "demo.png")


if __name__ == "__main__":
    main()
