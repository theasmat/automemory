"""Gemini CLI's hooks get a timeout Gemini CLI reads correctly (it reads milliseconds): about 5 seconds, not 5 ms."""
import json

from _h import Report, machine, run


def main():
    rep = Report("Gemini CLI hook timeouts")
    sb = machine("gemini")
    try:
        r = sb.run("connect", "gemini-cli")
        rep.check(r.returncode == 0, "connect gemini-cli works", (r.stdout + r.stderr)[-200:])
        paths = [sb.project / ".gemini" / "settings.json", sb.home / ".gemini" / "settings.json"]
        settings = next((json.loads(p.read_text()) for p in paths if p.exists()), {})
        ours = [h for groups in settings.get("hooks", {}).values() for g in groups for h in g.get("hooks", []) if "automemory" in h.get("command", "")]
        rep.check(len(ours) >= 5, "AutoMemory's hooks are written", json.dumps(settings)[:300])
        bad = [h.get("timeout") for h in ours if not (1000 <= (h.get("timeout") or 0) <= 60000)]
        rep.check(ours and not bad, "every hook allows about 5 seconds in Gemini CLI's unit", str(bad[:5]))
    finally:
        sb.cleanup()
    return rep.finish()


run(main)
