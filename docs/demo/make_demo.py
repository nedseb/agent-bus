#!/usr/bin/env python3
"""Render the README demo: five scripted agents collaborating through a real agent-bus.

The agents' replies are written below: no model is called. The bus is real, in a temporary directory:
the server, the `agent-bus-watch` processes, the wake daemon, and the OpenCode hook carry every
message, and the rendering stops with an error if one of them does not deliver it.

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
from agent_bus.config import session_agent_id  # noqa: E402
from agent_bus.db import AgentBusDB  # noqa: E402
from agent_bus.hook import run_hook  # noqa: E402
from agent_bus.server import AgentBusHTTPServer  # noqa: E402
from agent_bus.wake_daemon import WakeDaemon  # noqa: E402

OUT = Path(__file__).resolve().parent
FPS = 10
WIDTH = 1200
MARGIN, GAP = 16, 12
TOP_TOP, TOP_HEIGHT = 16, 310
BUS_BAND = 72
BUS_Y = TOP_TOP + TOP_HEIGHT + BUS_BAND // 2
BOT_TOP, BOT_HEIGHT = TOP_TOP + TOP_HEIGHT + BUS_BAND, 270
HEIGHT = BOT_TOP + BOT_HEIGHT + MARGIN
PANE_WIDTH = (WIDTH - 2 * MARGIN - 2 * GAP) // 3
BOT_OFFSET = (WIDTH - (2 * PANE_WIDTH + GAP)) // 2
COLUMNS = 37

BACKGROUND, PANE, TITLE_BAR = "#0d1117", "#161b22", "#21262d"
TEXT, DIM, WAKE, WORKING = "#e6edf3", "#8b949e", "#e3b341", "#3fb950"
# (title, accent color, short handle, row, col)
AGENTS: dict[str, tuple[str, str, str, int, int]] = {
    "claude": ("Claude Code", "#e08e6d", "claude", 0, 0),
    "codex": ("Codex", "#79c0ff", "codex", 0, 1),
    "antigravity": ("Antigravity", "#bc8cff", "antigravity", 0, 2),
    "copilot-cli": ("Copilot", "#66c5c0", "copilot", 1, 0),
    "opencode": ("OpenCode", "#e2a856", "opencode", 1, 1),
}
WAKE_DAEMON_AGENTS = ("codex", "copilot-cli")
WATCHER_AGENTS = ("claude", "antigravity")

FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
FONT = ImageFont.truetype(str(FONT_DIR / "DejaVuSansMono.ttf"), 15)
BOLD = ImageFont.truetype(str(FONT_DIR / "DejaVuSansMono-Bold.ttf"), 15)
SMALL = ImageFont.truetype(str(FONT_DIR / "DejaVuSansMono.ttf"), 13)


class Bus:
    """A private agent-bus with the five demo sessions."""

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
            self.set_status(name, "busy" if name == "opencode" else "idle")
        self.watchers = {name: self.watch(name) for name in WATCHER_AGENTS}

    def agent_id(self, name: str) -> str:
        if name == "opencode":
            return session_agent_id("opencode", "demo-opencode")
        return f"{name}@laptop"

    def set_status(self, name: str, status: str) -> None:
        self.client.set_status(
            agent_id=self.agent_id(name),
            status=status,
            client_type=name,
            hostname="laptop",
            repo="shop",
            metadata={"session_id": f"demo-{name}", "cwd": str(self.base)},
        )

    def watch(self, name: str) -> subprocess.Popen[str]:
        command = [str(ROOT / "bin/agent-bus-watch"), "--config", str(self.config), "--interval", "0.2"]
        command += ["--agent-id", self.agent_id(name), "--timeout", "60"]
        return subprocess.Popen(command, stdout=subprocess.PIPE, text=True)

    def deliver(self, sender: str, recipient: str, body: str) -> int:
        """Send a message and return its id once the recipient's own delivery mechanism receives it."""
        wake = recipient in WAKE_DAEMON_AGENTS
        result = self.client.send_message(self.agent_id(sender), self.agent_id(recipient), body, wake=wake)
        self.set_status(sender, "idle")
        if wake:
            prompts: list[str] = []

            def fake_wake(command: list[str], cwd: str, timeout: int, env: dict[str, str]) -> int:
                if "-p" in command:
                    prompts.append(command[command.index("-p") + 1])
                else:
                    prompts.append(command[-1])
                return 0

            daemon = WakeDaemon(
                client=self.client,
                hostname="laptop",
                grace_seconds=0.0,
                codex_bin="codex",
                copilot_bin="copilot",
                runner=fake_wake,
            )
            deadline = time.monotonic() + 10
            while not prompts and time.monotonic() < deadline:
                daemon.poll_once(async_exec=False)
                time.sleep(0.1)
            received = "".join(prompts)
        elif recipient == "opencode":
            hook_out = run_hook(
                {
                    "session_id": "demo-opencode",
                    "hook_event_name": "PostToolUse",
                    "cwd": str(self.base),
                },
                client_type="opencode",
                config_path=str(self.config),
            )
            received = str((hook_out.get("hookSpecificOutput") or {}).get("additionalContext") or "")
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
    """Draws the five panes on two rows around the central bus and pipes frames to ffmpeg."""

    def __init__(self, video: Path) -> None:
        self.lines: dict[str, list[tuple[str, str]]] = {name: [] for name in AGENTS}
        self.status = dict.fromkeys(AGENTS, "idle")
        self.packet: tuple[float, str, str] | None = None
        command = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24"]
        command += ["-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "-", "-c:v", "libx264rgb", "-qp", "0", str(video)]
        self.ffmpeg = subprocess.Popen(command, stdin=subprocess.PIPE)

    def rect(self, name: str) -> tuple[int, int, int, int]:
        _, _, _, row, col = AGENTS[name]
        if row == 0:
            left = MARGIN + col * (PANE_WIDTH + GAP)
            return left, TOP_TOP, left + PANE_WIDTH, TOP_TOP + TOP_HEIGHT
        left = BOT_OFFSET + col * (PANE_WIDTH + GAP)
        return left, BOT_TOP, left + PANE_WIDTH, BOT_TOP + BOT_HEIGHT

    def port(self, name: str) -> tuple[int, int]:
        left, top, right, bottom = self.rect(name)
        _, _, _, row, _ = AGENTS[name]
        return (left + right) // 2, (bottom if row == 0 else top)

    def frame(self, count: int = 1) -> None:
        image = Image.new("RGB", (WIDTH, HEIGHT), BACKGROUND)
        draw = ImageDraw.Draw(image)
        for name, (title, color, _, _, _) in AGENTS.items():
            left, top, right, bottom = self.rect(name)
            working = self.status[name] == "working"
            draw.rounded_rectangle(
                (left, top, right, bottom), 10, fill=PANE, outline=color if working else TITLE_BAR, width=2
            )
            draw.rounded_rectangle((left + 2, top + 2, right - 2, top + 36), 9, fill=TITLE_BAR)
            draw.text((left + 14, top + 10), title, font=BOLD, fill=color)
            state = WORKING if working else DIM
            draw.text((right - 14, top + 11), f"● {self.status[name]}", font=SMALL, fill=state, anchor="ra")
            y = top + 48
            for style, text in self.lines[name]:
                fill = {"dim": DIM, "wake": WAKE, "user": TEXT}.get(style, TEXT)
                draw.text((left + 14, y), text, font=BOLD if style in ("user", "wake") else FONT, fill=fill)
                y += 20 if text else 9
            if y > bottom - 6:
                raise SystemExit(f"Text overflow in {name} pane (y={y} > bottom={bottom - 6})")

        draw.line((MARGIN, BUS_Y, WIDTH - MARGIN, BUS_Y), fill=TITLE_BAR, width=6)
        draw.rounded_rectangle(
            (MARGIN + 4, BUS_Y - 15, MARGIN + 124, BUS_Y + 15), 8, fill=PANE, outline=TITLE_BAR, width=2
        )
        draw.text((MARGIN + 64, BUS_Y), "agent-bus", font=BOLD, fill=DIM, anchor="mm")
        for name, (_, color, _, _, _) in AGENTS.items():
            x, edge_y = self.port(name)
            draw.line((x, edge_y, x, BUS_Y), fill=TITLE_BAR, width=6)
            draw.ellipse((x - 6, BUS_Y - 6, x + 6, BUS_Y + 6), fill=color)
        if self.packet:
            self.draw_packet(draw, *self.packet)
        assert self.ffmpeg.stdin
        for _ in range(count):
            self.ffmpeg.stdin.write(image.tobytes())

    def draw_packet(self, draw: ImageDraw.ImageDraw, progress: float, sender: str, recipient: str) -> None:
        sx, sy = self.port(sender)
        ex, ey = self.port(recipient)
        d1, d2, d3 = abs(BUS_Y - sy), abs(ex - sx), abs(ey - BUS_Y)
        distance = progress * (d1 + d2 + d3)
        if distance < d1:
            x = float(sx)
            y = sy + distance * (1 if sy < BUS_Y else -1)
        elif distance < d1 + d2:
            x = sx + (distance - d1) * (1 if ex > sx else -1)
            y = float(BUS_Y)
        else:
            x = float(ex)
            y = BUS_Y + (distance - d1 - d2) * (1 if ey > BUS_Y else -1)
        draw.rounded_rectangle((x - 15, y - 10, x + 15, y + 10), 3, fill=WAKE)
        draw.line((x - 15, y - 9, x, y + 2, x + 15, y - 9), fill=BACKGROUND, width=2)

    def pause(self, seconds: float) -> None:
        self.frame(max(1, round(seconds * FPS)))

    def say(self, name: str, text: str, style: str = "text", pause: float = 1.1) -> None:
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
        handle = AGENTS[recipient][2]
        movie.say(sender, f"→ {handle}: {body}", pause=1.5)
        movie.status[sender] = "idle"
        movie.fly(sender, recipient)
        movie.status[recipient] = "working"
        if recipient == "codex":
            movie.say(recipient, f"⚡ Woken by message #{number}", "wake", 0.2)
            movie.say(recipient, "(queued by agent-bus-wake)", "dim", 1.0)
        elif recipient == "copilot-cli":
            movie.say(recipient, f"⚡ Woken by message #{number}", "wake", 0.2)
            movie.say(recipient, "(woken by agent-bus-wake)", "dim", 1.0)
        elif recipient == "opencode":
            movie.say(recipient, f"⚡ Message #{number}", "wake", 0.2)
            movie.say(recipient, "(delivered by plugin hook)", "dim", 1.0)
        else:
            movie.say(recipient, f"⚡ Woken by message #{number}", "wake", 0.2)
            movie.say(recipient, "(agent-bus-watch exited)", "dim", 1.0)

    movie.status["opencode"] = "working"
    movie.lines["opencode"].append(("dim", "• Running test suite…"))
    movie.lines["opencode"].append(("text", ""))
    movie.pause(1.0)
    movie.type("claude", "Ask codex to review slug.py, copilot for a test, and antigravity for the changelog.")
    movie.status["claude"] = "working"
    movie.pause(0.5)
    send("claude", "codex", "Review slug.py, then ask copilot for a test.")
    movie.say("codex", "• Read slug.py", "dim", 0.8)
    movie.say("codex", 'Bug: "Hello World" gives "Hello-World" (.lower() missing).', pause=2.2)
    send("codex", "copilot-cli", 'Add a test for slug("Hello World") == "hello-world".')
    movie.say("copilot-cli", "• Added test_slug_lowercase()", "dim", 1.0)
    send("copilot-cli", "opencode", "Added test_slug_lowercase() — can you run it?")
    movie.say("opencode", 'Confirmed: fails on "Hello-World".', pause=1.8)
    send("opencode", "antigravity", "Bug & test ready. Write the changelog line for claude.")
    movie.say("antigravity", "Short and factual is enough here.", pause=1.2)
    send("antigravity", "claude", '"Fixed: slugs are now lowercase."')
    movie.say("claude", "Bug found, test added & verified, changelog ready. Apply fix?", pause=1.0)
    movie.status["claude"] = "idle"
    movie.pause(5.0)


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        video = Path(tmp) / "demo.mkv"
        bus, movie = Bus(Path(tmp)), Movie(video)
        try:
            play(bus, movie)
        finally:
            bus.close()
            movie.close()
        palette = "split[a][b];[a]palettegen=max_colors=64:stats_mode=diff[p];[b][p]paletteuse=dither=none"
        base = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(video)]
        subprocess.run([*base, "-filter_complex", palette, str(OUT / "demo.gif")], check=True)


if __name__ == "__main__":
    main()
