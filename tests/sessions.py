"""Sessions for the tests: identifiers that give a readable address, and tool servers that say who calls."""

from __future__ import annotations

import os
from typing import Any
from unittest import mock

from agent_bus.address import build_address
from agent_bus.clients import CLIENTS, client_facts
from agent_bus.mcp_server import MCPBusServer


def session_id(address: str, known: str = "") -> str:
    """Return an identifier whose address is `address` (e.g. claude@h:a): `known` when it is right.

    Return "" for a name that is not an address. Two clients never have the same identifier: signs other than letters
    and digits do not count in an address.
    """
    place, _, code = address.rpartition(":")
    client, _, host = place.partition("@")
    if not host or build_address(client, host, known) == address:
        return known if host else ""
    return code + "-" * (1 + list(CLIENTS).index(client))


class SessionServer(MCPBusServer):
    """The tool server of one conversation, called as its client does."""

    def __init__(self, client_type: str, session: str, config: object) -> None:
        super().__init__(client_type, config_path=str(config))
        self.session = session

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any] | None:
        client = client_facts(self.client_type)
        environment = {}
        if req.get("method") == "tools/call":
            params = dict(req["params"])
            if client.call_argument:
                params["arguments"] = {**params.get("arguments", {}), client.call_argument: self.session}
            elif client.call_markers:
                params["_meta"] = {client.call_markers[0]: self.session}
            else:
                environment = {client.session_variable: self.session}
            req = {**req, "params": params}
        with mock.patch.dict(os.environ, environment):
            return super().handle_request(req)
