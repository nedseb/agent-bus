#!/usr/bin/env python3
"""Render the README demo: a user and five scripted agents working together through a real agent-bus.

The agents' replies are written below: no model is called. The bus is real, in a temporary directory:
the server, the `agent-bus-watch` processes, the wake daemon, and the OpenCode hook carry every
message, and the rendering stops with an error if one of them does not deliver it. The web page is
the real one too, filled in and captured in a headless Chrome.

Usage (needs ffmpeg, the DejaVu Sans Mono font, Node.js, and Chrome, whose command can be given in CHROME):
    uv run --no-project --with pillow==13.0.0 python docs/demo/make_demo.py
"""

from __future__ import annotations

import base64
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
from pathlib import Path
from typing import Any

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
# The page names the machines: it must not show the one that renders the demo
socket.gethostname = lambda: "laptop"
WATCH = f"""
import socket, sys
socket.gethostname = lambda: "laptop"
sys.path.insert(0, {str(ROOT)!r})
from agent_bus.watch import main
sys.exit(main())
"""
FPS = 10
WIDTH = 1200
MARGIN, GAP = 16, 12
TOP_TOP, TOP_HEIGHT = 16, 310
BUS_BAND = 72
BUS_Y = TOP_TOP + TOP_HEIGHT + BUS_BAND // 2
BOT_TOP, BOT_HEIGHT = TOP_TOP + TOP_HEIGHT + BUS_BAND, 270
HEIGHT = BOT_TOP + BOT_HEIGHT + MARGIN
PANE_WIDTH = (WIDTH - 2 * MARGIN - 2 * GAP) // 3
PAGE_SCALE = 1.15
PAGE_SIZE = (round((WIDTH - 2 * MARGIN - 4) / PAGE_SCALE), round((HEIGHT - 2 * MARGIN - 40) / PAGE_SCALE))
COLUMNS = 37

BACKGROUND, PANE, TITLE_BAR = "#0d1117", "#161b22", "#21262d"
TEXT, DIM, WAKE, WORKING = "#e6edf3", "#8b949e", "#e3b341", "#3fb950"
# (title, accent color, short handle, row, col)
PANES: dict[str, tuple[str, str, str, int, int]] = {
    "claude": ("Claude Code", "#e08e6d", "claude", 0, 0),
    "codex": ("Codex", "#79c0ff", "codex", 0, 1),
    "antigravity": ("Antigravity", "#bc8cff", "antigravity", 0, 2),
    "copilot-cli": ("Copilot", "#66c5c0", "copilot", 1, 0),
    "opencode": ("OpenCode", "#e2a856", "opencode", 1, 1),
    "user": ("You, on the web page", "#e6edf3", "you", 1, 2),
}
AGENTS = [name for name in PANES if name != "user"]
TITLES = {
    "claude": "Lowercase slugs",
    "codex": "Reviews",
    "antigravity": "Changelog",
    "copilot-cli": "Tests",
    "opencode": "Test runs",
}
REQUEST = "Review slug.py with codex. Ask for a test, and for a changelog line."
APPROVAL = "May I apply the fix to slug.py?"
WAKE_DAEMON_AGENTS = ("codex", "copilot-cli")
WATCHER_AGENTS = ("claude", "antigravity")

FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
FONT = ImageFont.truetype(str(FONT_DIR / "DejaVuSansMono.ttf"), 15)
BOLD = ImageFont.truetype(str(FONT_DIR / "DejaVuSansMono-Bold.ttf"), 15)
SMALL = ImageFont.truetype(str(FONT_DIR / "DejaVuSansMono.ttf"), 13)


class Bus:
    """A private agent-bus with the five demo sessions, and the web page of the user."""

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
        self.page = Page(f"{url}/login#{self.client.create_web_link()}")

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
            title=TITLES[name],
        )

    def watch(self, name: str) -> subprocess.Popen[str]:
        command = [sys.executable, "-c", WATCH, "--config", str(self.config), "--interval", "0.2"]
        command += ["--agent-id", self.agent_id(name), "--timeout", "60"]
        return subprocess.Popen(command, stdout=subprocess.PIPE, text=True)

    def deliver(self, sender: str, recipient: str, body: str, subject: str) -> int:
        """Send a message and return its id once the recipient's own delivery mechanism receives it."""
        wake = recipient in WAKE_DAEMON_AGENTS
        result = self.client.send_message(
            self.agent_id(sender), self.agent_id(recipient), body, subject, wake=wake, expects_reply="one"
        )
        self.set_status(sender, "idle")
        self.receive(recipient, body)
        return int(result["id"])

    def receive(self, recipient: str, body: str) -> None:
        """Check that a message sent to an agent reaches it, then show this agent at work."""
        wake = recipient in WAKE_DAEMON_AGENTS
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

    def answer(self, sender: str, recipient: str, body: str, reply_to: int) -> None:
        """Reply to a request, without showing it in the windows."""
        to = recipient if recipient == "user" else self.agent_id(recipient)
        self.client.send_message(self.agent_id(sender), to, body, reply_to=reply_to)
        if recipient in WATCHER_AGENTS:  # its watcher must be there for the next message
            self.receive(recipient, body)

    def close(self) -> None:
        self.page.close()
        for process in self.watchers.values():
            process.terminate()
            process.communicate()
        self.httpd.shutdown()
        self.httpd.server_close()


class Page:
    """The web page, in a headless Chrome."""

    def __init__(self, link: str) -> None:
        command = ["node", str(OUT / "page.mjs"), os.environ.get("CHROME", "google-chrome")]
        command += [*map(str, PAGE_SIZE), str(PAGE_SCALE)]
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.ask("open", url=link)
        self.until("document.querySelector('#app')?.hidden === false")
        self.js("document.body.spellcheck = false")

    def ask(self, action: str, **options: str) -> Any:
        assert self.process.stdin and self.process.stdout
        self.process.stdin.write(json.dumps({"action": action, **options}) + "\n")
        self.process.stdin.flush()
        answer = json.loads(self.process.stdout.readline())
        if "error" in answer:
            raise SystemExit(f"The web page failed: {answer['error']}")
        return answer["value"]

    def js(self, code: str) -> Any:
        return self.ask("js", code=code)

    def until(self, condition: str) -> None:
        """Wait until the page shows something, or stop."""
        deadline = time.monotonic() + 10
        while not self.js(f"Boolean({condition})"):
            if time.monotonic() > deadline:
                raise SystemExit(f"The web page never had: {condition}")
            time.sleep(0.1)

    def find(self, selector: str, text: str = "") -> str:
        """Return the code that finds an element that can be seen, by its selector and a part of its text."""
        wanted = f"{json.dumps(selector)})].find((e) => e.offsetParent && e.textContent.includes({json.dumps(text)}))"
        return f"[...document.querySelectorAll({wanted}"

    def snap(self) -> Image.Image:
        return Image.open(io.BytesIO(base64.b64decode(self.ask("snap")))).convert("RGB")

    def close(self) -> None:
        self.process.communicate()


class Movie:
    """Draws the panes on two rows around the central bus, or the web page, and pipes frames to ffmpeg."""

    def __init__(self, video: Path) -> None:
        self.lines: dict[str, list[tuple[str, str]]] = {name: [] for name in PANES}
        self.status = dict.fromkeys(PANES, "idle")
        self.pointer = (WIDTH * 0.55, HEIGHT * 0.6)
        self.packet: tuple[float, str, str] | None = None
        command = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24"]
        command += ["-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "-", "-c:v", "libx264rgb", "-qp", "0", str(video)]
        self.ffmpeg = subprocess.Popen(command, stdin=subprocess.PIPE)

    def rect(self, name: str) -> tuple[int, int, int, int]:
        _, _, _, row, col = PANES[name]
        if row == 0:
            left = MARGIN + col * (PANE_WIDTH + GAP)
            return left, TOP_TOP, left + PANE_WIDTH, TOP_TOP + TOP_HEIGHT
        left = MARGIN + col * (PANE_WIDTH + GAP)
        return left, BOT_TOP, left + PANE_WIDTH, BOT_TOP + BOT_HEIGHT

    def port(self, name: str) -> tuple[int, int]:
        left, top, right, bottom = self.rect(name)
        _, _, _, row, _ = PANES[name]
        # Apart, so that the dots of both rows can be seen on the bus
        return (left + right) // 2 + (-24 if row == 0 else 24), (bottom if row == 0 else top)

    def frame(self, count: int = 1) -> None:
        image = Image.new("RGB", (WIDTH, HEIGHT), BACKGROUND)
        draw = ImageDraw.Draw(image)
        for name, (title, color, _, _, _) in PANES.items():
            left, top, right, bottom = self.rect(name)
            working = self.status[name] == "working"
            draw.rounded_rectangle(
                (left, top, right, bottom), 10, fill=PANE, outline=color if working else TITLE_BAR, width=2
            )
            draw.rounded_rectangle((left + 2, top + 2, right - 2, top + 36), 9, fill=TITLE_BAR)
            draw.text((left + 14, top + 10), title, font=BOLD, fill=color)
            state = WORKING if working else DIM
            if name != "user":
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
        for name, (_, color, _, _, _) in PANES.items():
            x, edge_y = self.port(name)
            draw.line((x, edge_y, x, BUS_Y), fill=TITLE_BAR, width=6)
            draw.ellipse((x - 6, BUS_Y - 6, x + 6, BUS_Y + 6), fill=color)
        if self.packet:
            self.draw_packet(draw, *self.packet)
        self.write(image, count)

    def write(self, image: Image.Image, count: int = 1) -> None:
        assert self.ffmpeg.stdin
        for _ in range(count):
            self.ffmpeg.stdin.write(image.tobytes())

    def browser(self, page: Image.Image, count: int = 1) -> None:
        """Draw the web page in a window, with the pointer of the user."""
        image = Image.new("RGB", (WIDTH, HEIGHT), BACKGROUND)
        draw = ImageDraw.Draw(image)
        box = (MARGIN, MARGIN, WIDTH - MARGIN, HEIGHT - MARGIN)
        draw.rounded_rectangle(box, 10, fill=PANE, outline=TITLE_BAR, width=2)
        draw.rounded_rectangle((MARGIN + 2, MARGIN + 2, WIDTH - MARGIN - 2, MARGIN + 36), 9, fill=TITLE_BAR)
        draw.text((MARGIN + 14, MARGIN + 10), "Your browser", font=BOLD, fill=TEXT)
        image.paste(page, (MARGIN + 2, MARGIN + 37))
        x, y = self.pointer
        arrow = [(0, 0), (0, 22), (5, 17), (9, 26), (13, 24), (9, 16), (16, 16)]
        draw.polygon([(x + dx, y + dy) for dx, dy in arrow], fill="#000000", outline="#ffffff", width=2)
        self.write(image, count)

    def point(self, page: Page, target: str) -> None:
        """Move the pointer to an element of the page."""
        position = f"(() => {{ const r = {target}.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; }})()"
        x, y, width, height = page.js(position)
        goal = (MARGIN + 2 + (x + min(width / 2, 120)) * PAGE_SCALE, MARGIN + 37 + (y + height / 2) * PAGE_SCALE)
        start, picture = self.pointer, page.snap()
        for step in range(1, 9):
            part = 1 - (1 - step / 8) ** 2
            self.pointer = (start[0] + (goal[0] - start[0]) * part, start[1] + (goal[1] - start[1]) * part)
            self.browser(picture)

    def click(self, page: Page, target: str, shows: str, pause: float) -> None:
        self.point(page, target)
        page.js(f"{target}.click()")
        page.until(shows)
        time.sleep(0.2)
        self.browser(page.snap(), round(pause * FPS))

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


def ask_claude(bus: Bus, movie: Movie) -> int:
    """Write to Claude from the web page, and return the number of the message."""
    page = bus.page
    movie.browser(page.snap(), FPS)
    movie.click(page, page.find("#write"), page.find("select"), 0.6)
    recipient = page.find(".to select")
    movie.point(page, recipient)
    page.js(
        f"(() => {{ const s = {recipient}; s.value = {json.dumps(bus.agent_id('claude'))}; "
        "s.dispatchEvent(new Event('change')); document.querySelector('textarea').focus(); })()"
    )
    movie.browser(page.snap(), 8)
    for start in range(0, len(REQUEST), 5):
        page.ask("type", text=REQUEST[start : start + 5])
        movie.browser(page.snap())
    movie.browser(page.snap(), 8)
    movie.click(page, page.find(".write button"), page.find(".msg", REQUEST), 1.6)
    return int(page.js("location.hash.split('/').pop()"))


def show_approval(bus: Bus, movie: Movie) -> None:
    """Look at what the agents said, then at what waits for the user."""
    page = bus.page
    page.js("location.hash = '#all'")
    page.js("document.dispatchEvent(new Event('visibilitychange'))")
    page.until(page.find(".hero", APPROVAL))
    time.sleep(0.3)
    movie.browser(page.snap(), round(2.2 * FPS))
    movie.click(page, page.find(".row", "Review of slug.py"), page.find(".msg", "Hello-World"), 3.2)
    movie.click(page, page.find(".hero", APPROVAL), page.find(".ask"), 3.2)


def play(bus: Bus, movie: Movie) -> None:
    def arrive(sender: str, recipient: str, number: int) -> None:
        movie.status[sender] = "idle"
        movie.fly(sender, recipient)
        movie.status[recipient] = "working"
        how = {
            "codex": "(queued by agent-bus-wake)",
            "copilot-cli": "(woken by agent-bus-wake)",
            "opencode": "(delivered by plugin hook)",
        }.get(recipient, "(agent-bus-watch exited)")
        what = "Message" if recipient == "opencode" else "Woken by message"
        movie.say(recipient, f"⚡ {what} #{number}", "wake", 0.2)
        movie.say(recipient, how, "dim", 1.0)

    def send(sender: str, recipient: str, subject: str, body: str) -> int:
        number = bus.deliver(sender, recipient, body, subject)
        movie.say(sender, f"→ {PANES[recipient][2]}: {body}", pause=1.5)
        arrive(sender, recipient, number)
        return number

    movie.status["opencode"] = "working"
    movie.lines["opencode"].append(("dim", "• Running test suite…"))
    movie.lines["opencode"].append(("text", ""))
    request = ask_claude(bus, movie)
    bus.receive("claude", REQUEST)
    movie.say("user", f"→ claude: {REQUEST}", pause=1.2)
    arrive("user", "claude", request)
    review = send("claude", "codex", "Review of slug.py", "Review slug.py, then ask copilot for a test.")
    movie.say("codex", "• Read slug.py", "dim", 0.8)
    bug = 'Bug: "Hello World" gives "Hello-World" (.lower() missing).'
    movie.say("codex", bug, pause=2.0)
    test = send("codex", "copilot-cli", "Test for slug.py", 'Add a test for slug("Hello World") == "hello-world".')
    bus.answer("codex", "claude", bug, review)
    movie.say("copilot-cli", "• Added test_slug_lowercase()", "dim", 1.0)
    run = send("copilot-cli", "opencode", "Run the new test", "Added test_slug_lowercase() — can you run it?")
    bus.answer("copilot-cli", "codex", "Added `test_slug_lowercase()`.", test)
    movie.say("opencode", 'Confirmed: fails on "Hello-World".', pause=1.6)
    line = send("opencode", "antigravity", "Changelog line", "Bug & test ready. Write the changelog line for claude.")
    bus.answer("opencode", "copilot-cli", "It fails as expected.", run)
    movie.say("antigravity", "Short and factual is enough here.", pause=1.0)
    changelog = '"Fixed: slugs are now lowercase."'
    final = send("antigravity", "claude", "Changelog line ready", changelog)
    bus.answer("antigravity", "opencode", "Done.", line)
    bus.answer("claude", "antigravity", "Thank you.", final)
    movie.say("claude", APPROVAL, pause=1.2)
    bus.answer("claude", "user", "Bug found, test and changelog line ready.", request)
    bus.client.set_user_wait(bus.agent_id("claude"), APPROVAL)
    bus.set_status("claude", "idle")
    movie.status["claude"] = "idle"
    movie.say("user", "1 approval awaited", "wake", 1.2)
    show_approval(bus, movie)
    movie.lines["user"][-2:] = []
    movie.pause(0.6)
    movie.type("claude", "Yes, go ahead.")
    movie.status["claude"] = "working"
    movie.say("claude", "Fix applied.", pause=0.5)
    movie.status["claude"] = "idle"
    movie.pause(4.0)


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        video = Path(tmp) / "demo.mkv"
        bus, movie = Bus(Path(tmp)), Movie(video)
        try:
            play(bus, movie)
        finally:
            bus.close()
            movie.close()
        palette = "split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];[b][p]paletteuse=dither=none"
        base = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(video)]
        subprocess.run([*base, "-filter_complex", palette, str(OUT / "demo.gif")], check=True)


if __name__ == "__main__":
    main()
