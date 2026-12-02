"""Create isolated experiment directories named in the user's local timezone."""
from datetime import datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo

TIMEZONE = ZoneInfo("America/Belem")


def new_experiment(results: Path, kind: str, name: str | None = None, *, timestamp=None):
    started = (timestamp or datetime.now(TIMEZONE)).astimezone(TIMEZONE)
    results = results.resolve()
    results.mkdir(parents=True, exist_ok=True)
    identifier = started.strftime("%Y-%m-%d_%H-%M-%S")
    sequence = 1
    while True:
        output = results / (identifier if sequence == 1 else f"{identifier}_{sequence:02d}")
        try:
            output.mkdir()
            break
        except FileExistsError:
            sequence += 1
    manifest = {
        "id": output.name,
        "kind": kind,
        "name": name or kind,
        "started_at": started.isoformat(),
        "timezone": TIMEZONE.key,
    }
    (output / "experiment.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return output
