#!/usr/bin/env python3
"""Exploratory, paired-seed sensitivity study; never changes published parameters."""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import time

from analysis import simulation_metrics, validate_runs
from outputs import new_experiment
from run import HERE, ROOT, NS3, build, execute

# Declared before running: one assumption changed per case, relative to baseline.
VARIANTS = {
    "baseline-los": {},
    "uma": {"channel_condition": "uma"},
    "shadowing-los": {"shadowing_enabled": True},
    "rlf-persistence-2s": {"rlf_duration_s": 2.0},
    "rlf-threshold-minus10": {"rlf_sinr_threshold_db": -10.0},
    "one-layer": {"mimo_layers": 1},
    "arrivals-normal": {"arrival_distribution": "normal"},
}


def diagnostic_summary(directory, config):
    def window(filename):
        with (directory/filename).open() as stream:
            return [r for r in csv.DictReader(stream)
                    if config["warmup_s"] <= float(r["time"]) <= config["duration_s"]]
    samples=window("diagnostics.csv")
    reasons=Counter(f'{r["event"]}:{r["cause"]}' for r in window("radio-events.csv"))
    events=Counter(r["event"] for r in window("events.csv"))
    for event in ("call_blockage","radio_link_failure"):
        if sum(n for key,n in reasons.items() if key.startswith(event+":")) != events[event]:
            raise ValueError(f"Diagnostic/event mismatch: {event}")
    fields=("coverage_fraction","connected_users","offered_users","connected_below_sensitivity",
            "connected_below_sinr","mean_best_rx_dbm","mean_raw_load","saturated_cells")
    return {"sample_count":len(samples),"sample_means":{
        key:statistics.mean(float(r[key]) for r in samples) if samples else None for key in fields},
        "event_causes":dict(reasons)}


def write_summary(output, records):
    with (output/"runs.csv").open("w",newline="") as stream:
        columns=["variant","seed", "wall_seconds", *records[0]["metrics"],
                 *records[0]["diagnostics"]["sample_means"]]
        writer=csv.DictWriter(stream,fieldnames=columns);writer.writeheader()
        for row in records:
            writer.writerow({"variant":row["variant"],"seed":row["seed"],"wall_seconds":row["wall_seconds"],
                             **row["metrics"],**row["diagnostics"]["sample_means"]})
    summaries={}
    for name in dict.fromkeys(r["variant"] for r in records):
        group=[r for r in records if r["variant"]==name]
        summaries[name]={}
        for metric in group[0]["metrics"]:
            values=[r["metrics"][metric] for r in group if r["metrics"][metric] is not None]
            summaries[name][metric]={"n":len(values),"missing":len(group)-len(values),
                "mean":statistics.mean(values) if values else None,
                "sd":statistics.stdev(values) if len(values)>1 else None,
                "min":min(values) if values else None,"max":max(values) if values else None}
    (output/"summary.json").write_text(json.dumps({"runs":records,"descriptive":summaries},indent=2,allow_nan=False)+"\n")
    targets=json.loads((HERE/"figure6.json").read_text())["modes"]["disabled"]
    keys=["handovers","ping_pong_handovers","radio_link_failures","call_blockages","base_station_load","user_satisfaction"]
    lines=["# Sensibilidade exploratória do cenário sem CMF", "",
           "Unidade de repetição: semente da simulação. As mesmas sementes são usadas em cada hipótese.",
           "Todos os casos usam o backend interno para isolar o modelo de rádio e tráfego.",
           "Uma hipótese varia por vez em relação ao LoS original. Parâmetros publicados foram preservados.",
           "Valores são médias entre sementes; SD, mínimo, máximo e amostras individuais constam em summary.json e runs.csv.",
           "Não há testes de significância nem seleção automática de configuração por proximidade ao artigo.",
           "A satisfação é apenas entre chamadas admitidas e ainda não tem equivalência demonstrada com o artigo.", "",
           "| Hipótese | n | HO | Ping-pong | RLF | Bloqueios | Carga | Satisfação admitidas |",
           "|---|---:|---:|---:|---:|---:|---:|---:|"]
    def display(key,value):
        return "ausente" if value is None else (f"{value*100:.2f}%" if key in ("base_station_load","user_satisfaction") else f"{value:.1f}")
    lines.append("| Artigo | — | "+" | ".join(display(k,targets[k]) for k in keys)+" |")
    for name,group in summaries.items():
        lines.append(f"| {name} | {group['handovers']['n']} | "+" | ".join(display(k,group[k]['mean']) for k in keys)+" |")
    lines += ["", "As causas de RLF e bloqueio são registradas por evento em radio-events.csv, sem alterar os contadores existentes.",
              "A cobertura é a fração de todos os usuários com pelo menos uma célula acima da sensibilidade; não é a taxa de admissão.",
              "A carga bruta pode ultrapassar 100%; a métrica publicada mantém o recorte original em 100% por célula."]
    (output/"report.md").write_text("\n".join(lines)+"\n")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config",type=Path,default=HERE/"config.json")
    parser.add_argument("--output",type=Path,default=ROOT/"results")
    parser.add_argument("--seeds",type=int,nargs="+",default=[2023,2024,2025])
    parser.add_argument("--variants",choices=VARIANTS,nargs="+",default=list(VARIANTS))
    parser.add_argument("--duration",type=float,default=1000)
    parser.add_argument("--warmup",type=float,default=150)
    parser.add_argument("--jobs",type=int,default=4)
    args=parser.parse_args()
    if not 0<=args.warmup<args.duration or any(not 1<=s<=4294967295 for s in args.seeds):
        parser.error("Invalid measurement window or seed")
    if len(set(args.seeds))!=len(args.seeds):parser.error("Seeds must be distinct")
    output=new_experiment(args.output,"calibration","baseline-sensitivity")
    print("Calibration:",output,flush=True)
    base=json.loads(args.config.read_text())
    base.update(control_backend="internal",channel_condition="los",duration_s=args.duration,warmup_s=args.warmup)
    plan={"design":"exploratory one-factor-at-a-time, paired seeds", "baseline":base,
          "variants":{name:VARIANTS[name] for name in args.variants},"seeds":args.seeds,
          "selection":"No automatic fitting to Figure 6; all variants are reported"}
    (output/"plan.json").write_text(json.dumps(plan,indent=2)+"\n")
    binary=build(output,args.jobs)
    sources=[Path(__file__),HERE/"ns3/orange-cmf.cc",HERE/"include/cmf.hpp",HERE/"analysis.py",HERE/"run.py"]
    (output/"provenance.json").write_text(json.dumps({
        "ns3_commit":subprocess.check_output(["git","rev-parse","HEAD"],cwd=NS3,text=True).strip(),
        "source_sha256":{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
        "binary_sha256":hashlib.sha256(binary.read_bytes()).hexdigest()},indent=2)+"\n")
    records=[]
    for name in args.variants:
        for seed in args.seeds:
            folder=output/name/f"seed-{seed}";directory=folder/"disabled";directory.mkdir(parents=True)
            config=base|VARIANTS[name]|{"seed":seed}
            effective=folder/"config.json";effective.write_text(json.dumps(config,indent=2)+"\n")
            start=time.monotonic()
            execute([binary,f"--config={effective}",f"--output={directory}","--mode=disabled"],log=directory/"run.log",timeout=1800)
            run=simulation_metrics(directory)
            check=validate_runs({"disabled":directory})
            (folder/"validation.json").write_text(json.dumps(check,indent=2)+"\n")
            record={"variant":name,"seed":seed,"wall_seconds":time.monotonic()-start,
                    "metrics":run["metrics"],"diagnostics":diagnostic_summary(directory,config)}
            records.append(record);write_summary(output,records)
            print(name,seed,json.dumps(record),flush=True)
    print("Report:",output/"report.md",flush=True)

if __name__=="__main__":main()
