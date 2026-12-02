from datetime import datetime, timezone
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from outputs import new_experiment


def test_output_date_uses_belem_timezone(tmp_path):
    time = datetime(2026, 11, 25, 2, 30, 5, tzinfo=timezone.utc)
    directory = new_experiment(tmp_path / "results", "simulation", "LoS", timestamp=time)
    assert directory.name == "2026-11-24_23-30-05"
    manifest = json.loads((directory / "experiment.json").read_text())
    assert manifest["timezone"] == "America/Belem"
    assert manifest["name"] == "LoS"
    assert manifest["started_at"].endswith("-03:00")


def test_same_second_never_reuses_or_overwrites_an_experiment(tmp_path):
    time = datetime(2026, 11, 25, 12, tzinfo=timezone.utc)
    first = new_experiment(tmp_path, "simulation", timestamp=time)
    (first / "data.csv").write_text("preserved")
    second = new_experiment(tmp_path, "reference", timestamp=time)
    assert second.name == first.name + "_02"
    assert (first / "data.csv").read_text() == "preserved"
    assert json.loads((first / "experiment.json").read_text())["kind"] == "simulation"


def test_reference_and_simulation_default_to_the_same_results_root():
    import run
    parser = run.parser()
    assert parser.parse_args(["reference"]).output == run.ROOT / "results"
    assert parser.parse_args(["simulate"]).output == run.ROOT / "results"
