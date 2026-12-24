"""Write the README's table and the data for the run viewer from the results, so no number is typed by hand."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROWS = [
    ("once", "One answer, no tools"),
    ("errors", "+ can run its query in Spark"),
    ("no-notes", "+ can compare rows with Oracle"),
    ("full", "+ can look up dialect notes"),
]


REPEATS = ["full", "full-run-2", "full-run-3"]


def spread(values: list) -> str:
    low, high = min(values), max(values)
    return str(low) if low == high else f"{low} to {high}"


def table(results: dict[str, dict]) -> str:
    lines = [
        "| The model gets | Right | Wrong without saying so | Known to have failed | Tool calls per query "
        "| Seconds per query |",
        "|---|--:|--:|--:|--:|--:|",
    ]
    for key, label in ROWS:
        runs = [results[name] for name in (REPEATS if key == "full" else [key])]
        n = runs[0]["tasks"]
        # Without a comparison the model cannot know. A query Spark refuses at least shows that it failed.
        failed = [n - r["proven"] if key in ("no-notes", "full") else r["error"] for r in runs]
        cells = [
            label,
            spread([r["right"] for r in runs]) + f" of {n}",
            spread([r["silently_wrong"] for r in runs]),
            spread(failed),
            f"{sum(r['steps'] for r in runs) / len(runs) / n:.1f}",
            f"{sum(r['wall_seconds'] * r['parallel'] for r in runs) / len(runs) / n:.0f}",
        ]
        bold = "**" if key == "full" else ""
        lines.append("| " + " | ".join(f"{bold}{c}{bold}" for c in cells) + " |")
    lines += ["", "The last row is three runs, the others one. Seconds are with four queries at a time."]
    return "\n".join(lines)


def build(root: Path) -> None:
    results = {p.stem: json.loads(p.read_text()) for p in (root / "results").glob("*.json")}
    (root / "site/runs.json").write_text(json.dumps(results["full"], separators=(",", ":")))
    readme = root / "README.md"
    new = f"<!-- results -->\n{table(results)}\n<!-- /results -->"
    readme.write_text(re.sub(r"<!-- results -->.*?<!-- /results -->", lambda _: new, readme.read_text(), flags=re.S))
    print(table(results))
