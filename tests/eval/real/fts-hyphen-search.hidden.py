"""A search for a hyphenated word (clang-format, pre-commit) finds the note that has it."""
import json

from _h import Report, machine, run


def main():
    rep = Report("hyphenated search")
    sb = machine("fts")
    try:
        sb.mcp("memory.save", summary="Formatting", content="Always run clang-format before every commit", type="fact")
        sb.mcp("memory.save", summary="Hooks", content="The pre-commit hook runs the linters", type="fact")
        for q, want in (("clang-format", "clang-format"), ("pre-commit", "pre-commit hook")):
            got = json.dumps(sb.mcp("memory.search", query=q))
            rep.check(want in got, f"searching {q!r} finds the note", got[:200])
    finally:
        sb.cleanup()
    return rep.finish()


run(main)
