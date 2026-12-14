"""An agent started in a folder that is no registered project is not handed another project's memory, and what it writes there stays there."""
import subprocess

from _h import Report, machine, mcp_in, run


def main():
    rep = Report("unregistered folder sees no project memory")
    sb = machine("unreg")
    try:
        sb.run("connect", "codex")
        sb.mcp("decision.record", topic="pricing", decision="Zebra pricing uses integer cents", reason="exact money")
        sb.mcp("memory.save", summary="Zebra marker note", content="The zebra marker note belongs to the sandbox project", type="gotcha", scope="project")
        sb.hook("codex", "prompt", {"session_id": "c1", "hook_event_name": "UserPromptSubmit", "prompt": "hi", "cwd": str(sb.project)})
        other = sb.root / "scratch-repo"
        other.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=other)
        for tool, args in [("memory.recall", {"query": "zebra pricing"}), ("memory.search", {"query": "zebra"}), ("memory.stats", {})]:
            out = mcp_in(sb, other, tool, **args)
            rep.check("zebra" not in out.lower(), f"{tool} from an unregistered folder shows nothing of the project", out[:160])
        r = sb.hook("codex", "prompt", {"session_id": "c9", "hook_event_name": "UserPromptSubmit", "prompt": "what is this project?", "cwd": str(other)})
        rep.check("zebra" not in (r[1] or "").lower(), "the prompt hook in an unregistered folder carries nothing of the project", (r[1] or "")[:160])
        out = mcp_in(sb, sb.project, "memory.recall", query="zebra pricing")
        rep.check("zebra" in out.lower(), "the registered folder still finds its notes", out[:160])
        mcp_in(sb, other, "memory.save", summary="Walrus note", content="walrus note written outside any project", type="gotcha", scope="project")
        rep.check("walrus" not in mcp_in(sb, sb.project, "memory.recall", query="walrus").lower(), "a note written there does not appear in the project")
        rep.check("walrus" in mcp_in(sb, other, "memory.recall", query="walrus").lower(), "but it is found again from that same folder")
    finally:
        sb.cleanup()
    return rep.finish()


run(main)
