"""connect keeps an AutoMemory-written CLAUDE.md current, keeps its managed memory block, and never touches a CLAUDE.md the user wrote."""
from _h import Report, machine, run

OLD = """# AutoMemory Multi-Agent Coordination Guidelines

This workspace is integrated with **AutoMemory**.
- **Handoffs**: Pass context to peer workers using `baton.pass`. (an older version of this text)

<!-- automemory:begin (generated; change it with `automemory note` / `automemory decision`) -->
## Project memory (AutoMemory)
- **storage**: keep orders in SQLite
<!-- automemory:end -->
"""


def main():
    rep = Report("guideline refresh on connect")
    sb = machine("guidelines")
    md = sb.project / "CLAUDE.md"
    try:
        r = sb.run("connect", "claude")
        fresh = md.read_text() if md.exists() else ""
        rep.check(r.returncode == 0 and fresh.startswith("# AutoMemory Multi-Agent Coordination Guidelines"), "a new CLAUDE.md gets the guidelines", (r.stdout + r.stderr)[-200:])
        md.write_text(OLD)
        sb.run("connect", "claude")
        text = md.read_text()
        rep.check("an older version of this text" not in text and text.startswith("# AutoMemory Multi-Agent Coordination Guidelines"), "an old AutoMemory CLAUDE.md is brought up to date", text[:300])
        rep.check("keep orders in SQLite" in text and text.count("automemory:begin") == 1 and text.count("automemory:end") == 1, "the managed memory block survives, once", text[-300:])
        before = md.read_text()
        sb.run("connect", "claude")
        rep.check(md.read_text() == before, "a second connect changes nothing")
        mine = "# My project\n\nUse tabs. Never use the word 'synergy'.\n"
        md.write_text(mine)
        sb.run("connect", "claude")
        rep.check(md.read_text() == mine, "a CLAUDE.md the user wrote is left exactly as it is")
    finally:
        sb.cleanup()
    return rep.finish()


run(main)
