"""`agent-bus-open`: sign a browser in to the web page with a single-use link."""

from __future__ import annotations

import argparse
import sys
import webbrowser
from collections.abc import Sequence
from urllib.parse import urlsplit

from .client import AgentBusClient, AgentBusError


def _address(value: str) -> str:
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise argparse.ArgumentTypeError("expected an address such as https://machine.tailnet.ts.net:8765")
    return f"{parts.scheme}://{parts.netloc}"


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Open the agent-bus web page, signed in.")
    parser.add_argument("--print", action="store_true", dest="show", help="Print the link instead of opening it")
    parser.add_argument("--url", type=_address, help="Address of the bus in the link, for example its Tailscale one")
    parser.add_argument("--sign-out-all", action="store_true", help="Sign every browser out, and open nothing")
    parser.add_argument("--config", default=None, help="Path to config.json")
    args = parser.parse_args(argv)

    client = AgentBusClient(config_path=args.config)
    try:
        if args.sign_out_all:
            print(f"[agent-bus] Signed out {client.sign_out_browsers()} browser(s).")
            return
        link = f"{args.url or client.url}/login#{client.create_web_link()}"
    except AgentBusError as exc:
        print(f"[agent-bus] ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    if not args.show and webbrowser.open(link):
        print("[agent-bus] Opening the page in your browser.")
        return
    print("[agent-bus] Open this link within five minutes. It works once:")
    print(link)
