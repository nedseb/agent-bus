"""Write in each call to agent-bus which conversation makes it, when the agent did not write it, or wrote another one.

Claude Code does not say it to its tool servers. It runs this before every call to a tool of agent-bus, so it loads nothing else of the package. It does not
decide whether the tool is allowed.
"""

import json
import sys


def main() -> None:
    try:
        payload = json.load(sys.stdin)
        given = payload.get("tool_input") or {}
        arguments = {**given, "conversation": payload["session_id"]}
    except (ValueError, KeyError, TypeError, AttributeError):
        return  # the tool server then refuses the call, and says why
    if arguments == given:
        return  # in auto mode, Claude Code stops a call that a hook changes after its review
    output = {"hookEventName": "PreToolUse", "updatedInput": arguments}
    print(json.dumps({"hookSpecificOutput": output}))


if __name__ == "__main__":
    main()
