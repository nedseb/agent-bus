"""Tests that every copy of the facts about the clients says the same as `agent_bus/clients.py`."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from agent_bus.clients import CLIENTS, WAKEABLE_CLIENTS, client_facts

ROOT = Path(__file__).resolve().parent.parent


def found(pattern: str, path: str) -> str:
    match = re.search(pattern, (ROOT / path).read_text(), re.S)
    assert match, f"{path} does not have {pattern}"
    return match[1]


class ClientsTest(unittest.TestCase):
    def test_the_page_names_every_client(self) -> None:
        table = found(r"const CLIENTS = \{(.*?)\};", "agent_bus/web/logic.js")
        self.assertEqual(set(re.findall(r'^\s*"?([\w-]+)"?:', table, re.M)), set(CLIENTS))

    def test_the_page_knows_which_clients_run_in_the_background(self) -> None:
        listed = found(r"const inBackground = \(session\) => \[(.*?)\]", "agent_bus/web/logic.js")
        expected = {name for name, client in CLIENTS.items() if client.in_background}
        self.assertEqual(set(re.findall(r'"([\w-]+)"', listed)), expected)

    def test_the_installer_finds_every_client(self) -> None:
        script = (ROOT / "install.sh").read_text()
        self.assertEqual(set(re.findall(r"found\+=\(([\w-]+)\)", script)), set(CLIENTS))

    def test_the_installer_gives_the_wake_service_to_the_clients_that_it_can_wake(self) -> None:
        listed = found(r'case "\$client" in ([^)]*)\)\s*wake=\(--with-wake\)', "install.sh")
        self.assertEqual({name.strip() for name in listed.split("|")}, set(WAKEABLE_CLIENTS))

    def test_an_unknown_client_is_not_woken(self) -> None:
        unknown = client_facts("new-client")
        self.assertEqual((unknown.wake, unknown.watcher, unknown.processes), ("", False, ("new-client",)))


if __name__ == "__main__":
    unittest.main()
