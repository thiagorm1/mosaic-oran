"""Auditable KPI extraction. Published values are never inputs to the simulator."""
from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path
import statistics

MODES = ("disabled", "prioritize_mro", "prioritize_mlb")
REFERENCE_DIRS = dict(zip(MODES, ("no_CM", "prio_MRO", "prio_MLB")))
EVENTS = {
    "handovers": "handover", "ping_pong_handovers": "ping_pong_handover",
    "radio_link_failures": "radio_link_failure", "call_blockages": "call_blockage",
}
LABELS = {
    "user_satisfaction": "Satisfação dos usuários (%)",
    "handovers": "Handovers",
    "ping_pong_handovers": "Handovers ping-pong",
    "radio_link_failures": "Falhas de enlace",
    "call_blockages": "Bloqueios de chamadas",
    "base_station_load": "Carga média das células (%)",
}
RATIOS = {"user_satisfaction", "base_station_load", "offered_user_satisfaction"}


def read_rows(path: Path):
    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or "time" not in reader.fieldnames:
            raise ValueError(f"Missing time column: {path}")
        previous = -math.inf
        for row in reader:
            time = float(row["time"])
            if not math.isfinite(time) or time < previous:
                raise ValueError(f"Non-finite or unordered timestamps: {path}")
            previous = time
            yield time, row


def in_window(time: float, warmup: float, duration: float):
    # No rounding: e.g. 149.999999999 remains before warmup.
    return warmup <= time <= duration


def sample_mean(path: Path, column: str, warmup: float, duration: float):
    values = [float(row[column]) for time, row in read_rows(path)
              if in_window(time, warmup, duration)]
    valid = [value for value in values if math.isfinite(value)]
    return {
        "value": statistics.mean(valid) if valid else None,
        "valid_samples": len(valid), "nonfinite_samples": len(values) - len(valid),
    }


def reference_metrics(directory: Path, warmup=150.0, duration=1000.0):
    metrics, samples, files = {}, {}, []
    for metric, prefix, column in (("base_station_load", "avail", "availability"),
                                    ("user_satisfaction", "satis", "satisfaction")):
        paths = list(directory.glob(f"{prefix}_*.csv"))
        if len(paths) != 1:
            raise ValueError(f"Expected one {prefix} CSV in {directory}, got {len(paths)}")
        file = paths[0]
        stats = sample_mean(file, column, warmup, duration)
        if stats["value"] is None:
            raise ValueError(f"No finite samples after warmup: {file}")
        metrics[metric] = 1 - stats["value"] if prefix == "avail" else stats["value"]
        samples[metric] = stats
        files.append(file)
    for metric, prefix in zip(EVENTS, ("ho", "pp", "rlf", "cb")):
        paths = list(directory.glob(f"{prefix}_*.csv"))
        if len(paths) != 1:
            raise ValueError(f"Expected one {prefix} CSV in {directory}")
        files.append(paths[0])
        metrics[metric] = sum(in_window(t, warmup, duration) for t, _ in read_rows(paths[0]))
    return {"metrics": metrics, "sample_diagnostics": samples,
            "source_sha256": {file.name: hashlib.sha256(file.read_bytes()).hexdigest() for file in files}}


def simulation_metrics(directory: Path):
    metadata = json.loads((directory / "metadata.json").read_text())
    warmup, duration = (metadata["config"][key] for key in ("warmup_s", "duration_s"))
    metrics, diagnostics = {}, {}
    for metric in ("base_station_load", "user_satisfaction", "offered_user_satisfaction"):
        stats = sample_mean(directory / "kpis.csv", metric, warmup, duration)
        metrics[metric] = stats["value"]
        diagnostics[metric] = stats
    for metric, event in EVENTS.items():
        metrics[metric] = sum(row["event"] == event and in_window(t, warmup, duration)
                              for t, row in read_rows(directory / "events.csv"))
    commands = list(read_rows(directory / "commands.csv"))
    metrics["conflicting_commands"] = sum(row["conflict"] != "none" for _, row in commands)
    metrics["rejected_commands"] = sum(row["accepted"] == "0" for _, row in commands)
    return {"metrics": metrics, "sample_diagnostics": diagnostics,
            "backend": metadata["backend"], "config": metadata["config"],
            "source_sha256": {name: hashlib.sha256((directory / name).read_bytes()).hexdigest()
                              for name in ("kpis.csv", "events.csv", "commands.csv", "cells.csv")}}


def validate_runs(directories: dict[str, Path]):
    """Check workload pairing and event/accounting invariants across actual runs."""
    reference_attempts = reference_topology = reference_users = reference_demand = None
    checks = {}
    for mode, directory in directories.items():
        rows = [row for _, row in read_rows(directory / "events.csv")]
        attempts = [(row["time"], row["user"]) for row in rows if row["event"] == "call_attempt"]
        config=json.loads((directory/"metadata.json").read_text())["config"]
        independent=config.get("arrival_clock","idle")=="independent"
        offered=[(row["time"],row["user"]) for row in rows if row["event"]=="traffic_arrival"] if independent else attempts
        demand=(directory/"traffic.csv").read_bytes() if independent else None
        if independent:
            busy=sum(row["event"]=="traffic_busy" for row in rows)
            if len(offered)!=len(attempts)+busy:raise ValueError("Traffic arrival accounting mismatch")

        if reference_attempts is None:
            reference_attempts = offered
            reference_demand = demand
            reference_topology = (directory / "topology.csv").read_bytes()
            reference_users = (directory / "users.csv").read_bytes()
        elif offered != reference_attempts or demand != reference_demand or (directory / "topology.csv").read_bytes() != reference_topology or (directory / "users.csv").read_bytes() != reference_users:
            raise ValueError(f"Unpaired workload/topology across policies: {mode}")
        admitted = sum(row["event"] == "call_admitted" for row in rows)
        blocked = sum(row["event"] == "call_blockage" for row in rows)
        if len(attempts) != admitted + blocked:
            raise ValueError(f"Admission accounting mismatch: {mode}")
        last_handover, previous_handover = {}, {}
        handovers = set()
        window = json.loads((directory / "metadata.json").read_text())["config"]["ping_pong_window_s"]
        for row in rows:
            if row["event"] == "call_attempt":
                last_handover.pop(row["user"], None)
            elif row["event"] == "handover":
                key = (row["time"], row["user"], row["source_cell"], row["target_cell"])
                handovers.add(key)
                previous_handover[row["user"]] = last_handover.get(row["user"])
                last_handover[row["user"]] = row
            elif row["event"] == "ping_pong_handover":
                key = (row["time"], row["user"], row["source_cell"], row["target_cell"])
                if key not in handovers:
                    raise ValueError(f"Ping-pong without handover: {mode}")
                previous = previous_handover.get(row["user"])
                if previous is None or previous["source_cell"] != row["target_cell"] or previous["target_cell"] != row["source_cell"] or float(row["time"]) - float(previous["time"]) > window + 1e-8:
                    raise ValueError(f"Invalid A-B-A ping-pong sequence: {mode}")
        for _, row in read_rows(directory / "kpis.csv"):
            if not 0 <= float(row["base_station_load"]) <= 1 or not 0 <= int(row["active_users"]) <= int(row["offered_users"]):
                raise ValueError(f"Invalid load/user accounting: {mode}")
            for metric in ("user_satisfaction", "offered_user_satisfaction"):
                value = float(row[metric])
                if math.isfinite(value) and not 0 <= value <= 1:
                    raise ValueError(f"Invalid satisfaction: {mode}")
        for _, row in read_rows(directory / "commands.csv"):
            if mode == "disabled" and row["accepted"] != "1":
                raise ValueError("Disabled CMF rejected a command")
            priority = "MRO" if mode == "prioritize_mro" else "MLB"
            if mode != "disabled" and row["source"] == priority and row["accepted"] != "1":
                raise ValueError("Highest priority command rejected")
        checks[mode] = {"offered_calls": len(attempts), "admitted_calls": admitted,
                        "blocked_calls": blocked, "paired_workload": True,
                        "event_and_kpi_invariants": "passed"}
    return checks


def write_report(runs: dict, output: Path, provenance: str):
    """Keep author data, Figure 6 and generated simulation in separate report families."""
    if not runs:
        raise ValueError("At least one completed mode is required")
    output.mkdir(parents=True, exist_ok=True)
    reference = json.loads((Path(__file__).parent / "figure6.json").read_text())["modes"]
    report = {"provenance": provenance, "runs": runs, "published_figure6": reference,
              "comparison": [], "changes_vs_disabled": {}}
    for mode, run in runs.items():
        for key, expected in reference[mode].items():
            observed = run["metrics"].get(key)
            report["comparison"].append({
                "mode": mode, "metric": key, "observed": observed, "figure6": expected,
                "difference": None if observed is None else observed - expected,
                "difference_unit": "fraction (multiply by 100 for percentage points)" if key in RATIOS else "events",
            })
    if "disabled" in runs:
        for mode, run in runs.items():
            if mode == "disabled":
                continue
            changes = {}
            for metric, value in run["metrics"].items():
                baseline = runs["disabled"]["metrics"].get(metric)
                if value is not None and baseline is not None:
                    changes[metric] = {"absolute": value - baseline,
                                       "relative_percent": 100 * (value / baseline - 1) if baseline else None}
            report["changes_vs_disabled"][mode] = changes
    (output / "summary.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    with (output / "comparison.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=report["comparison"][0].keys())
        writer.writeheader()
        writer.writerows(report["comparison"])
    lines = [f"# {provenance}", "", "Each event is counted once in [warmup, duration].",
             "Means use finite post-warmup samples. Missing observations remain missing.", "",
             "| Metric | Mode | Observed | Figure 6 | Difference |", "|---|---|---:|---:|---:|"]
    for row in report["comparison"]:
        key = row["metric"]
        def display(value):
            if value is None:
                return "no samples"
            return f"{100*value:.4f}%" if key in RATIOS else str(value)
        difference = row["difference"]
        delta = "n/a" if difference is None else (f"{100*difference:+.4f} pp" if key in RATIOS else f"{difference:+g}")
        lines.append(f"| {key} | {row['mode']} | {display(row['observed'])} | {display(row['figure6'])} | {delta} |")
    (output / "report.md").write_text("\n".join(lines) + "\n")
    is_author = provenance.startswith("Author")
    (output / "assessment.json").write_text(json.dumps({
        "provenance": provenance,
        "is_new_simulation": not is_author,
        "external_flexric": all(run.get("backend", "").startswith("ns3-flexric-e2") for run in runs.values()),
        "e2_transport": all(run.get("backend", "").startswith("ns3-flexric-e2") for run in runs.values()),
        "all_three_modes_present": set(runs) == set(MODES),
        "figure6_all_event_counts_match": all(row["difference"] == 0 for row in report["comparison"] if row["metric"] not in RATIOS),
        "note": "Author MRO raw CSVs differ by one handover and one ping-pong from Figure 6." if is_author else
                "System-level adaptation with documented assumptions; numerical equivalence to the original simulator has not been established."
    }, indent=2) + "\n")
    return report


def plot_comparison(report: dict, output: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    metrics = list(LABELS)
    modes = [mode for mode in MODES if mode in report["runs"]]
    fig, axes = plt.subplots(2, 3, figsize=(14, 8))
    for axis, metric in zip(axes.flat, metrics):
        scale = 100 if metric in RATIOS else 1
        x = list(range(len(modes)))
        observed = [report["runs"][m]["metrics"].get(metric) for m in modes]
        axis.bar([i - .18 for i in x], [math.nan if v is None else v*scale for v in observed],
                 width=.36, label="Recalculado" if report["provenance"].startswith("Author") else "Nova simulação")
        axis.bar([i + .18 for i in x], [report["published_figure6"][m][metric]*scale for m in modes],
                 width=.36, label="Figura 6", color="#e8a33e")
        axis.set_xticks(x, [m.replace("prioritize_", "Prio ") for m in modes])
        axis.set_title(LABELS[metric])
        axis.grid(axis="y", alpha=.2)
    axes.flat[0].legend()
    fig.suptitle(report["provenance"] + " — comparação com o artigo", fontsize=12)
    fig.tight_layout()
    fig.savefig(output / "figure6-comparison.svg")
    fig.savefig(output / "figure6-comparison.png", dpi=150)
    plt.close(fig)
