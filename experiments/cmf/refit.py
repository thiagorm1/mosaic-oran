#!/usr/bin/env python3
"""Fit explicit model assumptions to Figure 6; validate on held-out seeds.
This is calibration against published aggregates, not independent reproduction.
"""
import argparse
import hashlib
import itertools
import json
import math
from pathlib import Path
import shutil
import statistics
import subprocess
import time

from analysis import simulation_metrics, validate_runs, write_report, plot_comparison
from calibrate import diagnostic_summary
from outputs import new_experiment
from run import HERE, ROOT, NS3, build, execute

TARGETS=json.loads((HERE/'figure6.json').read_text())['modes']
METRICS=tuple(TARGETS['disabled'])
COUNTS={'handovers','ping_pong_handovers','radio_link_failures','call_blockages'}
MODES=('disabled','prioritize_mro','prioritize_mlb')


def score(metrics, mode='disabled', duration=1000, warmup=150):
    """Equal weight squared log ratios; normalize screening event exposure only."""
    terms={}
    for key,target in TARGETS[mode].items():
        observed=metrics[key]
        if observed is None or not math.isfinite(observed) or observed<0:
            return float('inf'),{}
        if key in COUNTS:observed*=850/(duration-warmup)
        epsilon=1 if key in COUNTS else 1e-6
        terms[key]=math.log((observed+epsilon)/(target+epsilon))**2
    return statistics.mean(terms.values()),terms


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'results')
    parser.add_argument('--jobs',type=int,default=4)
    args=parser.parse_args()
    root=new_experiment(args.output,'calibrated-search','figure6-independent-arrivals-calibration')
    print('Fit:',root,flush=True)
    base=json.loads((HERE/'config.json').read_text())|{'channel_condition':'los','control_backend':'internal','arrival_clock':'independent','arrival_distribution':'normal'}
    plan={
      'design':'adaptive exploratory calibration against Figure 6, not reproduction',
      'training_seed':2023,'held_out_seeds':[2026,2027],
      'screening':{'duration_s':600,'warmup_s':150,'modes':['disabled'],
                   'event_count_normalization':'multiply by 850/450 for ranking only; raw data retained'},
      'objective':'equal-weight mean squared log ratios of all six Figure 6 metrics; count pseudocount 1',
      'initial_grid':{'planning_margins_in_signal':[True,False],
                      'handover_admission':['capacity','coverage'],
                      'recover_after_rlf':[False],'mimo_layers':[2,1]},
      'refinement':'top 1 screening case; control cadence 0.25/2s, efficiency gap 0.75/3, shadowing on, RLF persistence 2s',
      'finalists':'top 2 screened configurations, full 1000s, three modes, seed 2023',
      'selection':'lowest mean score over all three training modes; then held-out seeds without retuning',
      'published_parameters':'power, bandwidth, sensitivity, geometry, users, mobility, traffic means and published mapping tables fixed',
      'capacity_note':'mimo_layers is effective rank, not a change in published 2x2 antenna geometry',
      'base_config':base,
      'additional_hypothesis':'independent normal request arrivals, busy requests ignored; not confirmed author semantics',
      'reference_evidence':'Original blocked-event same-user gaps include 8.38s and a median near 23s, incompatible with adding a nominal 60s duration to every blocked attempt.'}
    (root/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    binary=build(root,args.jobs)
    sources=[Path(__file__),HERE/'ns3/orange-cmf.cc',HERE/'include/cmf.hpp',HERE/'analysis.py',HERE/'run.py',HERE/'calibrate.py']
    (root/'provenance.json').write_text(json.dumps({
      'ns3_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=NS3,text=True).strip(),
      'source_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
      'binary_sha256':hashlib.sha256(binary.read_bytes()).hexdigest()},indent=2)+'\n')
    results=[];screened=[];cache=set()
    def run(label,config,modes,seed,duration):
        folder=root/label/f'seed-{seed}';folder.mkdir(parents=True,exist_ok=True)
        effective=config|{'seed':seed,'duration_s':duration,'warmup_s':150}
        cfgfile=folder/'config.json';cfgfile.write_text(json.dumps(effective,indent=2)+'\n')
        runs={};scores=[]
        for mode in modes:
            directory=folder/mode;directory.mkdir()
            start=time.monotonic()
            execute([binary,f'--config={cfgfile}',f'--output={directory}',f'--mode={mode}'],log=directory/'run.log',timeout=1800)
            run=simulation_metrics(directory);value,terms=score(run['metrics'],mode,duration,150)
            runs[mode]=run;scores.append(value)
            record={'label':label,'seed':seed,'mode':mode,'duration_s':duration,'score':value,'score_terms':terms,
                    'metrics':run['metrics'],'diagnostics':diagnostic_summary(directory,effective),
                    'wall_seconds':time.monotonic()-start}
            results.append(record)
            (root/'runs.json').write_text(json.dumps(results,indent=2,allow_nan=False)+'\n')
            print(label,seed,mode,'score=',round(value,5),json.dumps(run['metrics']),flush=True)
        (folder/'validation.json').write_text(json.dumps(validate_runs({m:folder/m for m in modes}),indent=2)+'\n')
        if duration==1000:write_report(runs,folder,'Calibrated ns-3 model; fitted to Figure 6, not an independent reproduction')
        return statistics.mean(scores)
    def screen(config,label):
        identity=json.dumps(config,sort_keys=True)
        if identity in cache:return
        cache.add(identity)
        value=run(label,config,['disabled'],2023,600)
        screened.append({'label':label,'score':value,'config':config})
        (root/'screening.json').write_text(json.dumps(sorted(screened,key=lambda r:r['score']),indent=2)+'\n')
    for i,(margins,admission,recovery,layers) in enumerate(itertools.product([True,False],['capacity','coverage'],[False],[2,1])):
        config=base|{'planning_margins_in_signal':margins,'handover_admission':admission,
                     'recover_after_rlf':recovery,'recovery_retry_s':1.,'mimo_layers':layers}
        screen(config,f'grid-{i:02d}')
    initial=sorted(screened,key=lambda r:r['score'])[:1]
    for i,parent in enumerate(initial):
        modifications=[{'controller_period_s':.25,'control_lease_s':.275},
                       {'controller_period_s':2.,'control_lease_s':2.2},
                       {'spectral_efficiency_gap':.75},{'spectral_efficiency_gap':3.},
                       {'shadowing_enabled':True},{'rlf_duration_s':2.}]
        for j,change in enumerate(modifications):screen(parent['config']|change,f'refine-{i}-{j}')
    finalists=sorted(screened,key=lambda r:r['score'])[:2]
    trained=[]
    for i,candidate in enumerate(finalists):
        label=f'finalist-{i}';value=run(label,candidate['config'],MODES,2023,1000)
        trained.append({'label':label,'training_score':value,'screening_label':candidate['label'],'config':candidate['config']})
    trained.sort(key=lambda r:r['training_score'])
    selected=trained[0];config=selected['config']|{'duration_s':1000.,'warmup_s':150.,'seed':2023}
    (root/'selected-config.json').write_text(json.dumps(config,indent=2)+'\n')
    selection={'selection_uses_training_only':True,'selected':selected,'finalists':trained}
    (root/'selection.json').write_text(json.dumps(selection,indent=2)+'\n')
    for seed in (2026,2027):run('held-out',config,MODES,seed,1000)
    lines=['# Calibração exploratória contra a Figura 6','',
      'O perfil foi escolhido por erro conjunto dos seis indicadores nos três modos, na semente 2023.',
      'As sementes 2026 e 2027 ficaram reservadas para avaliação posterior, sem novo ajuste.',
      'A satisfação mantém a definição da implementação, cuja equivalência com o artigo não foi estabelecida.',
      'Este resultado é ajuste a agregados publicados, não reprodução independente do simulador original.','',
      '| Modo | Indicador | Artigo | Treino 2023 | Média reservada 2026/2027 |',
      '|---|---|---:|---:|---:|']
    def fmt(k,v):return f'{100*v:.3f}%' if k not in COUNTS else f'{v:.1f}'
    for mode in MODES:
        train=next(r for r in results if r['label']==selected['label'] and r['mode']==mode)
        held=[r for r in results if r['label']=='held-out' and r['mode']==mode]
        for key,target in TARGETS[mode].items():
            lines.append(f'| {mode} | {key} | {fmt(key,target)} | {fmt(key,train["metrics"][key])} | {fmt(key,statistics.mean(r["metrics"][key] for r in held))} |')
    lines+=['','Configuração escolhida: selected-config.json. Todos os candidatos, inclusive piores, estão em runs.json e screening.json.',
            'O plano e os hashes das fontes foram registrados antes da seleção. Cada caso conserva CSVs, diagnóstico e validação.']
    (root/'report.md').write_text('\n'.join(lines)+'\n')
    print('Selected:',root/'selected-config.json',flush=True);print('Report:',root/'report.md',flush=True)

if __name__=='__main__':main()
