"""Write in each call to agent-bus which conversation makes it: Claude Code does not say it to its tool servers.

Claude Code runs this before every call to a tool of agent-bus, so it loads nothing else of the package. It does not
decide whether the tool is allowed.
"""

import json
import sys


def main() -> None:
    try:
        payload = json.load(sys.stdin)
        arguments = {**(payload.get("tool_input") or {}), "conversation": payload["session_id"]}
    except (ValueError, KeyError, TypeError, AttributeError):
        return  # the tool server then refuses the call, and says why
    output = {"hookEventName": "PreToolUse", "updatedInput": arguments}
    print(json.dumps({"hookSpecificOutput": output}))


if __name__ == "__main__":
    main()
