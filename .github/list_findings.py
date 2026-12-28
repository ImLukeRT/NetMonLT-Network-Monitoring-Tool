"""Print CodeQL's findings from a folder of SARIF files, and fail if one is not reviewed."""

import json
import sys
from pathlib import Path

# Looked at and found harmless, for one rule in one file each. A new kind of finding, or the same
# kind somewhere else, still fails.
OWN_WORDS = "the text is a sentence written in the code, not a stack trace (tests/test_errors.py)"
REVIEWED = {
    ("py/stack-trace-exposure", "src/netmonlt/api.py"): OWN_WORDS,
    ("py/stack-trace-exposure", "src/netmonlt/login.py"): OWN_WORDS,
    ("py/stack-trace-exposure", "src/netmonlt/webapp.py"): OWN_WORDS,
    ("py/polynomial-redos", "src/netmonlt/webhook.py"):
        "addresses are limited to 1,024 characters first (tests/test_webhook.py)",
}


def main(folder: str) -> int:
    files = sorted(Path(folder).rglob("*.sarif"))
    if not files:
        print("No results were found, so nothing was checked.")
        return 1
    new = 0
    for file in files:
        for run in json.loads(file.read_text(encoding="utf-8"))["runs"]:
            for result in run.get("results", []):
                place = result["locations"][0]["physicalLocation"]
                path = place["artifactLocation"]["uri"]
                reason = REVIEWED.get((result["ruleId"], path))
                new += reason is None
                print(f"{'reviewed' if reason else 'NEW'}  {result['ruleId']}  "
                      f"{path}:{place.get('region', {}).get('startLine', '?')}  "
                      f"{reason or result['message']['text']}")
    print(f"{new} new finding(s)")
    return 1 if new else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
