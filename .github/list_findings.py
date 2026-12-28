"""Print the findings in a folder of SARIF files, and fail if there are any."""

import json
import sys
from pathlib import Path

found = 0
files = sorted(Path(sys.argv[1]).rglob("*.sarif"))
if not files:
    sys.exit("no results were found, so nothing was checked")
for file in files:
    for run in json.loads(file.read_text(encoding="utf-8"))["runs"]:
        for result in run.get("results", []):
            if result.get("suppressions"):
                continue
            place = result["locations"][0]["physicalLocation"]
            line = place.get("region", {}).get("startLine", "?")
            print(f"{result['ruleId']}  {place['artifactLocation']['uri']}:{line}  "
                  f"{result['message']['text']}")
            found += 1
sys.exit(f"{found} finding(s)" if found else 0)
