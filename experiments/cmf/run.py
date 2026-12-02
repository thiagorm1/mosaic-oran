#!/usr/bin/env python3
"""Build/run the ns-3 adaptation, or independently reanalyse author CSVs."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys

from analysis import (MODES, REFERENCE_DIRS, plot_comparison, reference_metrics,
                      simulation_metrics, validate_runs, write_report)
from outputs import new_experiment
from e2_runner import build_flexric, run_e2

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NS3 = ROOT / "ns-O-RAN-flexric/mmwave-LENA-oran"
SUPPLEMENT = ROOT / "references/O-RAN_CMF_CM2023"
SUPPLEMENT_COMMIT = "52a2e771591a4ff4a789c67a2093a45a1567f283"
SUPPLEMENT_URL = "https://github.com/czezy/O-RAN_CMF_CM2023.git"


def environment():
    env = os.environ.copy()
    prefix = ROOT / ".local"
    for variable, values in {
        "PATH": [prefix / "bin"],
        "LD_LIBRARY_PATH": [prefix / "lib", prefix / "lib/flexric"],
        "LIBRARY_PATH": [prefix / "lib"],
        "CPLUS_INCLUDE_PATH": [prefix / "include", prefix / "include/e2sim"],
        "CMAKE_PREFIX_PATH": [prefix],
    }.items():
        env[variable] = ":".join(map(str, values)) + (":" + env[variable] if env.get(variable) else "")
    env["CCACHE_DIR"] = str(ROOT / ".cache/ccache")
    return env


def execute(command, *, cwd=ROOT, log=None, timeout=900):
    print("Running:", " ".join(map(str, command)), flush=True)
    with (log.open("w") if log else open(os.devnull, "w")) as stream:
        process = subprocess.Popen(list(map(str, command)), cwd=cwd, env=environment(),
                                   stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            code = process.wait(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            raise
    if code:
        if log:
            print(log.read_text(errors="replace")[-8000:], file=sys.stderr)
        raise RuntimeError(f"Command exited {code}; log: {log}")


def fetch_reference():
    if not SUPPLEMENT.exists():
        SUPPLEMENT.parent.mkdir(exist_ok=True)
        execute(["git", "clone", SUPPLEMENT_URL, SUPPLEMENT], timeout=120)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=SUPPLEMENT, text=True).strip()
    if commit != SUPPLEMENT_COMMIT:
        raise ValueError(f"Supplement revision mismatch: {commit}; expected {SUPPLEMENT_COMMIT}")
    # Data changes must not silently masquerade as the pinned author dataset.
    if subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no"], cwd=SUPPLEMENT):
        raise ValueError("Author supplement has modified tracked files; restore/inspect them before analysis")


def build(output: Path, jobs: int):
    if jobs < 1:
        raise ValueError("jobs must be positive")
    if not (NS3 / "cmake-cache/CMakeCache.txt").exists():
        raise ValueError("Install Orange-Nuclear first: bash scripts/build.sh")
    overlay = NS3 / "scratch/orange-cmf"
    overlay.mkdir(exist_ok=True)
    for source in (HERE / "ns3").iterdir():
        if source.is_file():
            shutil.copy2(source, overlay / source.name)
    shutil.copy2(HERE / "include/cmf.hpp", overlay / "cmf.hpp")
    for name in ("wire.h", "ns3_e2.hpp"):
        shutil.copy2(HERE / "e2" / name, overlay / name)
    output.mkdir(parents=True, exist_ok=True)
    # Explicit configure ensures discovery of the new scratch directory before selecting its target.
    execute(["cmake", "-S", NS3, "-B", NS3 / "cmake-cache"], log=output / "configure.log")
    execute(["cmake", "--build", NS3 / "cmake-cache", "--target", "orange-cmf", "-j", jobs],
            log=output / "build.log")
    binary = NS3 / "build/scratch/orange-cmf/orange-cmf"
    if not binary.is_file():
        raise ValueError(f"Built executable not found: {binary}")
    return binary


def run_reference(args):
    fetch_reference()
    output = new_experiment(args.output, "reference", args.name)
    print("Experiment:", output, flush=True)
    runs = {mode: reference_metrics(SUPPLEMENT / "simulation_results" / directory,
                                    args.warmup, args.duration)
            for mode, directory in REFERENCE_DIRS.items()}
    report = write_report(runs, output, "Author CSV reanalysis (not a new simulation)")
    sources += sorted((HERE / "e2").glob("*.py")) + sorted((HERE / "e2").glob("*.cmake"))
    manifest = {"url": SUPPLEMENT_URL, "commit": SUPPLEMENT_COMMIT,
                "warmup_s": args.warmup, "duration_s": args.duration,
                "known_difference": "MRO CSVs contain 14492 handovers and 11869 ping-pongs after t>=150; Figure 6 prints 14493 and 11870."}
    (output / "provenance.json").write_text(json.dumps(manifest, indent=2) + "\n")
    if not args.no_plot:
        plot_comparison(report, output)
    print(json.dumps({mode: run["metrics"] for mode, run in runs.items()}, indent=2))
    print("Report:", output / "report.md")


def run_simulation(args):
    config = json.loads(args.config.read_text())
    for key, value in (("duration_s", args.duration), ("warmup_s", args.warmup),
                       ("users", args.users), ("seed", args.seed), ("rng_run", args.rng_run),
                       ("arrival_distribution", args.arrival_distribution),
                       ("channel_condition", args.channel_condition),
                       ("control_backend", args.backend)):
        if value is not None:
            config[key] = value
    if not 0 <= config["warmup_s"] < config["duration_s"]:
        raise ValueError("Require 0 <= warmup < duration; specify --warmup for short tests")
    if config["users"] < 1 or not 1 <= config["seed"] <= 4294967295 or config["rng_run"] < 1:
        raise ValueError("Invalid users, seed or RNG run")
    output = new_experiment(args.output, "simulation", args.name)
    print("Experiment:", output, flush=True)
    destinations = {mode: output / mode for mode in args.modes}
    for directory in destinations.values():
        if any(directory.glob("*.csv")) or (directory / "metadata.json").exists():
            raise ValueError(f"Refusing to overwrite experiment data: {directory}")
    effective = output / "config.json"
    effective.write_text(json.dumps(config, indent=2) + "\n")
    external = config.get("control_backend", "internal") == "e2"
    if external:
        build_flexric(output, execute)
    binary = build(output, args.jobs)
    sources = [HERE / "ns3/orange-cmf.cc", HERE / "include/cmf.hpp", HERE / "analysis.py",
               HERE / "run.py", HERE / "outputs.py", HERE / "e2_runner.py", HERE / "ns3/CMakeLists.txt"]
    sources += sorted((HERE / "e2").glob("*.c")) + sorted((HERE / "e2").glob("*.cc")) + sorted((HERE / "e2").glob("*.h*"))
    manifest = {
        "backend": "ns3-flexric-e2-system-level-adaptation" if external else "ns3-system-level-adaptation",
        "external_flexric": external, "e2_transport": external,
        "source_sha256": {str(file.relative_to(ROOT)): hashlib.sha256(file.read_bytes()).hexdigest() for file in sources},
        "config_sha256": hashlib.sha256(effective.read_bytes()).hexdigest(),
        "ns3_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=NS3, text=True).strip(),
        "supplement_commit": SUPPLEMENT_COMMIT,
    }
    (output / "provenance.json").write_text(json.dumps(manifest, indent=2) + "\n")
    runs = {}
    for mode, directory in destinations.items():
        directory.mkdir(exist_ok=True)
        if external:
            run_e2(binary, effective, mode, directory, environment, args.timeout)
        else:
            execute([binary, f"--config={effective}", f"--output={directory}", f"--mode={mode}"],
                    log=directory / "run.log", timeout=args.timeout)
        runs[mode] = simulation_metrics(directory)
        # Preserve intermediate completed modes if a subsequent run fails.
        report = write_report(runs, output, "New ns-3 system-level adaptation (not an exact reproduction)")
        print(mode, json.dumps(runs[mode]["metrics"]), flush=True)
    if not args.no_plot:
        plot_comparison(report, output)
    (output / "validation.json").write_text(json.dumps(validate_runs(destinations), indent=2) + "\n")
    print("Report:", output / "report.md")


def run_report(args):
    output = args.input.resolve()
    directories = {mode: output / mode for mode in MODES
                   if (output / mode / "metadata.json").exists()}
    if not directories:
        raise ValueError(f"No completed simulation modes found: {output}")
    validation = validate_runs(directories)
    runs = {mode: simulation_metrics(directory) for mode, directory in directories.items()}
    report = write_report(runs, output, "New ns-3 system-level adaptation (not an exact reproduction)")
    (output / "validation.json").write_text(json.dumps(validation, indent=2) + "\n")
    (output / "analysis-provenance.json").write_text(json.dumps({
        "analysis_sha256": hashlib.sha256((HERE / "analysis.py").read_bytes()).hexdigest(),
        "note": "Reports regenerated from preserved raw simulation outputs; simulation provenance unchanged."
    }, indent=2) + "\n")
    if not args.no_plot:
        plot_comparison(report, output)
    print("Report:", output / "report.md")


def parser():
    main = argparse.ArgumentParser(description=__doc__)
    sub = main.add_subparsers(dest="command", required=True)
    reference = sub.add_parser("reference", help="Recalculate author data, independently of simulator")
    reference.add_argument("--output", type=Path, default=ROOT / "results",
                           help="Results root; a new date/time directory is created inside it")
    reference.add_argument("--name", help="Experiment label stored in experiment.json")
    reference.add_argument("--warmup", type=float, default=150)
    reference.add_argument("--duration", type=float, default=1000)
    reference.add_argument("--no-plot", action="store_true")
    reference.set_defaults(func=run_reference)
    report = sub.add_parser("report", help="Reanalyse saved simulation outputs without rerunning ns-3")
    report.add_argument("--input", type=Path, required=True)
    report.add_argument("--no-plot", action="store_true")
    report.set_defaults(func=run_report)
    simulate = sub.add_parser("simulate", help="Build and run new ns-3 adaptation in all three modes")
    simulate.add_argument("--config", type=Path, default=HERE / "config.json")
    simulate.add_argument("--output", type=Path, default=ROOT / "results",
                          help="Results root; a new date/time directory is created inside it")
    simulate.add_argument("--name", help="Experiment label stored in experiment.json")
    simulate.add_argument("--modes", nargs="+", choices=MODES, default=list(MODES))
    simulate.add_argument("--duration", type=float)
    simulate.add_argument("--warmup", type=float)
    simulate.add_argument("--users", type=int)
    simulate.add_argument("--seed", type=int)
    simulate.add_argument("--rng-run", type=int)
    simulate.add_argument("--arrival-distribution", choices=("poisson", "normal"))
    simulate.add_argument("--channel-condition", choices=("uma", "los", "nlos"))
    simulate.add_argument("--backend", choices=("internal", "e2"), help="Logical agents or real FlexRIC/E2 xApps")
    simulate.add_argument("--jobs", type=int, default=4)
    simulate.add_argument("--timeout", type=float, default=1800, help="Wall-clock seconds per mode")
    simulate.add_argument("--no-plot", action="store_true")
    simulate.set_defaults(func=run_simulation)
    return main


if __name__ == "__main__":
    args = parser().parse_args()
    try:
        if args.command == "reference" and not 0 <= args.warmup < args.duration:
            raise ValueError("Require 0 <= warmup < duration")
        args.func(args)
    except (ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"CMF error: {error}", file=sys.stderr)
        sys.exit(1)
