import csv
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analysis import reference_metrics, sample_mean, simulation_metrics, validate_runs


def write_csv(path, columns, rows):
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(columns)
        writer.writerows(rows)


def test_warmup_is_inclusive_but_does_not_round_earlier_events(tmp_path):
    write_csv(tmp_path / "avail_test.csv", ["time", "availability"],
              [(149, 1), (150, .2), (1000, .4), (1001, 0)])
    write_csv(tmp_path / "satis_test.csv", ["time", "satisfaction"],
              [(149, 0), (150, "nan"), (151, .8), (1000, 1)])
    for prefix in ("ho", "pp", "rlf", "cb"):
        write_csv(tmp_path / f"{prefix}_test.csv", ["time", "user"],
                  [(149.999999999, 1), (150, 1), (1000, 1), (1000.1, 1)])
    result = reference_metrics(tmp_path)
    assert result["metrics"]["handovers"] == 2
    assert result["metrics"]["base_station_load"] == pytest.approx(.7)
    assert result["metrics"]["user_satisfaction"] == pytest.approx(.9)
    assert result["sample_diagnostics"]["user_satisfaction"]["nonfinite_samples"] == 1


def test_empty_metric_is_not_misrepresented_as_zero(tmp_path):
    path = tmp_path / "kpis.csv"
    write_csv(path, ["time", "satisfaction"], [(0, "nan"), (1, "nan")])
    result = sample_mean(path, "satisfaction", 0, 1)
    assert result["value"] is None
    assert result["valid_samples"] == 0


def test_unordered_time_is_rejected(tmp_path):
    path = tmp_path / "kpis.csv"
    write_csv(path, ["time", "satisfaction"], [(1, .9), (0, .8)])
    with pytest.raises(ValueError, match="unordered"):
        sample_mean(path, "satisfaction", 0, 2)


def test_simulation_counts_events_after_warmup_not_last_cumulative_value(tmp_path):
    import json
    (tmp_path / "metadata.json").write_text(json.dumps({"config": {"warmup_s": 1, "duration_s": 3},
                                                       "backend": "test"}))
    write_csv(tmp_path / "kpis.csv", ["time", "base_station_load", "user_satisfaction", "offered_user_satisfaction"],
              [(0, .1, 1, 1), (1, .8, .9, .7), (2, .6, .7, .5), (3, .4, .8, .6)])
    write_csv(tmp_path / "events.csv", ["time", "event"],
              [(0, "handover"), (1, "handover"), (2, "call_blockage"), (3, "ping_pong_handover")])
    write_csv(tmp_path / "commands.csv", ["time", "accepted", "conflict"], [(1, 0, "indirect")])
    (tmp_path / "cells.csv").write_text("time,cell\n")
    result = simulation_metrics(tmp_path)["metrics"]
    assert result["handovers"] == 1
    assert result["ping_pong_handovers"] == 1
    assert result["radio_link_failures"] == 0
    assert result["rejected_commands"] == 1
    assert result["base_station_load"] == pytest.approx(.6)


def test_pinned_author_data_recovers_counts_and_exposes_figure_discrepancy():
    root = Path(__file__).resolve().parents[3]
    data = root / "references/O-RAN_CMF_CM2023/simulation_results"
    if not data.exists():
        pytest.skip("Download author supplement using run.py reference")
    baseline = reference_metrics(data / "no_CM")["metrics"]
    mro = reference_metrics(data / "prio_MRO")["metrics"]
    mlb = reference_metrics(data / "prio_MLB")["metrics"]
    assert baseline["handovers"] == 15701
    assert baseline["call_blockages"] == 2832
    assert mro["handovers"] == 14492  # Figure 6 prints 14493; never overwrite raw counts.
    assert mro["ping_pong_handovers"] == 11869
    assert mlb["radio_link_failures"] == 308


@pytest.fixture
def generated_run(tmp_path):
    import json
    directory = tmp_path / "disabled"
    directory.mkdir()
    (directory / "metadata.json").write_text(json.dumps({"config": {"ping_pong_window_s": 10}}))
    (directory / "topology.csv").write_text("cell,x,y\n1,0,0\n2,600,0\n")
    (directory / "users.csv").write_text("user,x,y\n1,0,0\n")
    write_csv(directory / "events.csv", ["time", "event", "user", "source_cell", "target_cell"],
              [(0, "call_attempt", 1, 0, 0), (0, "call_admitted", 1, 0, 1),
               (1, "handover", 1, 1, 2), (2, "handover", 1, 2, 1),
               (2, "ping_pong_handover", 1, 2, 1)])
    write_csv(directory / "kpis.csv", ["time", "base_station_load", "active_users", "offered_users", "user_satisfaction", "offered_user_satisfaction"],
              [(1, .6, 1, 1, 1, 1)])
    write_csv(directory / "commands.csv", ["time", "source", "accepted"], [(1, "MRO", 1)])
    return directory


def test_generated_event_and_admission_invariants(generated_run):
    result = validate_runs({"disabled": generated_run})
    assert result["disabled"]["admitted_calls"] == 1
    assert result["disabled"]["event_and_kpi_invariants"] == "passed"


def test_generated_ping_pong_requires_actual_reverse_handover(generated_run):
    write_csv(generated_run / "events.csv", ["time", "event", "user", "source_cell", "target_cell"],
              [(0, "call_attempt", 1, 0, 0), (0, "call_admitted", 1, 0, 1),
               (1, "handover", 1, 1, 2), (2, "handover", 1, 2, 3),
               (2, "ping_pong_handover", 1, 2, 3)])
    with pytest.raises(ValueError, match="A-B-A"):
        validate_runs({"disabled": generated_run})


def test_policies_must_use_identical_offered_workloads(generated_run, tmp_path):
    import shutil
    other = tmp_path / "prioritize_mro"
    shutil.copytree(generated_run, other)
    path = other / "events.csv"
    path.write_text(path.read_text().replace("call_attempt,1", "call_attempt,2"))
    with pytest.raises(ValueError, match="Unpaired workload"):
        validate_runs({"disabled": generated_run, "prioritize_mro": other})


def test_independent_arrivals_pair_exogenous_demand_not_policy_dependent_attempts(generated_run,tmp_path):
    import json,shutil
    metadata={'config':{'ping_pong_window_s':10,'arrival_clock':'independent'}}
    (generated_run/'metadata.json').write_text(json.dumps(metadata))
    (generated_run/'traffic.csv').write_text('time,user,duration_s\n0,1,60\n20,1,60\n')
    columns=['time','event','user','source_cell','target_cell']
    write_csv(generated_run/'events.csv',columns,[(0,'traffic_arrival',1,0,0),
        (0,'call_attempt',1,0,0),(0,'call_admitted',1,0,1),
        (20,'traffic_arrival',1,0,0),(20,'traffic_busy',1,1,0)])
    other=tmp_path/'prioritize_mro';shutil.copytree(generated_run,other)
    write_csv(other/'events.csv',columns,[(0,'traffic_arrival',1,0,0),
        (0,'call_attempt',1,0,0),(0,'call_blockage',1,0,0),
        (20,'traffic_arrival',1,0,0),(20,'call_attempt',1,0,0),(20,'call_admitted',1,0,1)])
    assert validate_runs({'disabled':generated_run,'prioritize_mro':other})['prioritize_mro']['paired_workload']
    (other/'traffic.csv').write_text('time,user,duration_s\n0,1,60\n20,1,30\n')
    with pytest.raises(ValueError,match='Unpaired workload'):
        validate_runs({'disabled':generated_run,'prioritize_mro':other})
