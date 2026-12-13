import asyncio
import json
from pathlib import Path

DATA = json.loads((Path(__file__).resolve().parents[1] / "data/northstar_v24.json")
                  .read_text(encoding="utf-8"))


def search_issues():
    return [i for i in DATA["issues"] if i["status"] == "open"]


def read_ci_results():
    return DATA["ci"]


def inspect_changes():
    return DATA["changes"]


def read_release_notes():
    return DATA["release_notes"]


def check_dependencies():
    return DATA["dependencies"]


def summarize_findings():
    blockers = sum(i["severity"] == "blocker" for i in search_issues())
    failures = sum(j["status"] == "failed" for j in read_ci_results())
    return {"project": DATA["project"], "blockers": blockers, "failed_ci": failures,
            "decision": "NO-GO" if blockers or failures else "GO"}


TOOLS = {fn.__name__: fn for fn in (
    search_issues, read_ci_results, inspect_changes, read_release_notes,
    check_dependencies, summarize_findings
)}


async def execute(name, delay):
    await asyncio.sleep(delay)
    return TOOLS[name]()
