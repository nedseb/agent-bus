"""The user as a correspondent of the bus: a name that no agent can use."""

from __future__ import annotations

USER = "user"


def is_user(name: object) -> bool:
    return isinstance(name, str) and name.strip().casefold() == USER


def refuse_reserved(*identities: object) -> None:
    """Raise ValueError if a client with the shared token acts under the name of the user.

    It avoids confusion between agents and the user. It is not a barrier against a malicious program of the
    same account, which can read the shared token.
    """
    if any(is_user(identity) for identity in identities):
        raise ValueError(f"The name `{USER}` is reserved for the user. Choose another name.")
