#!/usr/bin/env python3
"""Run paired-seed, resumable three-mode E2 repetitions with a frozen runtime."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
import csv
import fcntl
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import resource
import shutil
import signal
import statistics
import subprocess
import sys
import time
import traceback

import analysis
import e2_runner
import run
from fit_validation import validate_recovery
from outputs import new_experiment

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
MODES=('disabled','prioritize_mro','prioritize_mlb')
METRICS=('handovers','ping_pong_handovers','radio_link_failures','call_blockages',
         'base_station_load','user_satisfaction','offered_user_satisfaction')


def now():return datetime.now(timezone.utc).isoformat()

def sha(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
    return digest.hexdigest()


def atomic(path,value):
    temporary=Path(str(path)+'.tmp')
    with temporary.open('w') as stream:
        json.dump(value,stream,indent=2,allow_nan=False);stream.write('\n');stream.flush();os.fsync(stream.fileno())
    temporary.replace(path)


def seeds(start,count,step=5000003):
    # Current C++ per-user stream keys span [seed+1000003, seed+3017830].
    # A >5M separation prevents exact key reuse across rounds and stream families.
    if count<1 or start<1 or step<1 or start+(count-1)*step>4294967295:
        raise ValueError('Invalid distinct seed range')
    return [start+i*step for i in range(count)]


def repetition_config(base,index,seed):
    return base|{'seed':seed,'rng_run':1,'control_backend':'e2',
                 'repetition':{'index':index,'paired_seed':seed}}


@contextmanager
def locked(path):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a+') as stream:
        try:fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError(f'Another E2 batch already holds {path}')
        try:yield
        finally:fcntl.flock(stream,fcntl.LOCK_UN)


def checked_result(folder,config_hash):
    marker=folder/'result.json'
    if not marker.exists():return None
    result=json.loads(marker.read_text())
    if result['config_sha256']!=config_hash:raise ValueError('Checkpoint configuration changed')
    directory=folder/result['attempt']
    for name,digest in result['file_sha256'].items():
        if sha(directory/name)!=digest:raise ValueError(f'Checkpoint data changed: {directory/name}')
    return result


def summarize(root,rounds):
    """Only complete three-mode repetitions enter descriptive estimates."""
    rows=[];stats={};differences={}
    for repetition in rounds:
        for mode in MODES:
            rows.append({'round':repetition['index'],'seed':repetition['seed'],'mode':mode,
                         **{key:repetition['modes'][mode]['metrics'][key] for key in METRICS}})
    with (root/'round-metrics.csv.tmp').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=['round','seed','mode',*METRICS]);writer.writeheader();writer.writerows(rows)
    (root/'round-metrics.csv.tmp').replace(root/'round-metrics.csv')
    for mode in MODES:
        stats[mode]={}
        for metric in METRICS:
            values=[r[metric] for r in rows if r['mode']==mode]
            if any(v is None or not math.isfinite(v) for v in values):raise ValueError(f'Missing/nonfinite metric: {mode}/{metric}')
            stats[mode][metric]={'n':len(values),'mean':statistics.mean(values) if values else None,
                                'sd':statistics.stdev(values) if len(values)>1 else None,
                                'median':statistics.median(values) if values else None,
                                'min':min(values) if values else None,'max':max(values) if values else None}
    for mode in MODES[1:]:
        differences[mode]={}
        for metric in METRICS:
            values=[r['modes'][mode]['metrics'][metric]-r['modes']['disabled']['metrics'][metric] for r in rounds]
            differences[mode][metric]={'n':len(values),'mean_difference':statistics.mean(values) if values else None,
                                      'sd_difference':statistics.stdev(values) if len(values)>1 else None}
    atomic(root/'summary.json',{'completed_rounds':len(rounds),'unit':'one seed, paired across the three modes',
                               'descriptive':stats,'paired_differences_vs_disabled':differences})
    targets=json.loads((HERE/'figure6.json').read_text())['modes']
    lines=['# Rodadas E2 do perfil calibrado','',f'Rodadas completas: {len(rounds)}. Cada rodada contém os três modos.',
           'Médias entre sementes; desvios, medianas e dados individuais em summary.json e round-metrics.csv.',
           'Amostras temporais não são repetições independentes. Estimativas parciais usam somente rodadas completas.',
           'Satisfação entre admitidos mantém a definição do modelo calibrado.','',
           '| Modo | Indicador | n | Média | Desvio entre rodadas | Artigo |','|---|---|---:|---:|---:|---:|']
    def fmt(k,v):
        if v is None:return '—'
        return f'{100*v:.4f}%' if k not in METRICS[:4] else f'{v:.3f}'
    for mode in MODES:
        for key in METRICS:
            value=stats[mode][key]
            spread=fmt(key,value['sd'])
            if value['sd'] is not None and key not in METRICS[:4]:spread=f"{100*value['sd']:.4f} p.p."
            lines.append(f'| {mode} | {key} | {value["n"]} | {fmt(key,value["mean"])} | {spread} | {fmt(key,targets[mode][key]) if key in targets[mode] else "—"} |')
    temp=root/'report.md.tmp';temp.write_text('\n'.join(lines)+'\n');temp.replace(root/'report.md')


def compress_artifacts(directory):
    archives=[]
    files=list(directory.glob('*.log'))+list((directory/'db').rglob('*'))
    for path in files:
        if not path.is_file() or path.suffix=='.gz':continue
        original_hash=sha(path);archive=path.with_name(path.name+'.gz')
        with path.open('rb') as source,archive.open('wb') as target:
            with gzip.GzipFile(filename='',fileobj=target,mode='wb',mtime=0) as compressed:
                shutil.copyfileobj(source,compressed)
        archives.append({'original':str(path.relative_to(directory)),
                         'archive':str(archive.relative_to(directory)),
                         'original_sha256':original_hash,'archive_sha256':sha(archive)})
        path.unlink()
    return archives


def dependencies(binary,env):
    text=subprocess.check_output(['ldd',str(binary)],env=env,text=True,stderr=subprocess.STDOUT)
    if 'not found' in text:raise RuntimeError(text)
    return [Path(m.group(1)) for line in text.splitlines() if (m:=re.search(r'(?:=>\s+|^\s*)(/\S+)',line))]


def frozen_environment(root):
    env=os.environ.copy()
    env['LD_LIBRARY_PATH']=str(root/'runtime/lib')
    for name in ('ORANGE_CMF_DEBUG_RIC','ORANGE_CMF_DEBUG_XAPP','ORANGE_CMF_TRACE','ORANGE_CMF_TRACE_SHUTDOWN'):
        env.pop(name,None)
    return env


def prepare(root,plan):
    if (root/'runtime.json').exists():return json.loads((root/'runtime.json').read_text())
    project=Path(plan['project_root'])
    # Build with the captured sources, then copy executables and all project DSOs.
    run.ROOT=project;run.HERE=HERE;run.NS3=project/'ns-O-RAN-flexric/mmwave-LENA-oran'
    e2_runner.ROOT=project;e2_runner.HERE=HERE;e2_runner.FLEXRIC=project/'flexric'
    e2_runner.build_flexric(root,run.execute)
    scenario=run.build(root,plan['jobs'])
    bundle=root/'runtime';(bundle/'bin').mkdir(parents=True,exist_ok=True);(bundle/'lib').mkdir(exist_ok=True)
    binaries={'scenario':scenario,'ric':project/'flexric/build/examples/ric/nearRT-RIC',
              'xapp':project/'flexric/build/examples/xApp/c/orange/xapp_cmf'}
    runtime={};hashes={};external={}
    for key,source in binaries.items():
        target=bundle/'bin'/key;shutil.copy2(source,target);runtime[key]=str(target)
    plugins=bundle/'plugins';plugins.mkdir(exist_ok=True)
    for source in (project/'.local/lib/flexric').glob('*.so'):
        shutil.copy2(source,plugins/source.name)
    runtime['plugins']=str(plugins)
    ini=bundle/'flexric.conf';shutil.copy2(project/'.local/etc/flexric/flexric.conf',ini)
    runtime['config']=str(ini)
    for binary in [*binaries.values(),*plugins.glob('*.so')]:
        for dependency in dependencies(binary,run.environment()):
            if dependency.is_relative_to(project):
                target=bundle/'lib'/dependency.name
                if target.exists() and sha(target)!=sha(dependency):raise RuntimeError('Conflicting library basename')
                if not target.exists():shutil.copy2(dependency,target)
            else:external[str(dependency)]=sha(dependency)
    for file in bundle.rglob('*'):
        if file.is_file():hashes[str(file.relative_to(root))]=sha(file)
    # Verify the frozen loader path actually resolves every project dependency here.
    for binary in [Path(runtime[k]) for k in ('scenario','ric','xapp')]:
        for dependency in dependencies(binary,frozen_environment(root)):
            if dependency.is_relative_to(project) and not dependency.is_relative_to(bundle):
                raise RuntimeError(f'Unfrozen project dependency: {dependency}')
    runtime|={'file_sha256':hashes,'system_library_sha256':external,
              'ns3_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=run.NS3,text=True).strip(),
              'flexric_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=project/'flexric',text=True).strip()}
    atomic(root/'runtime.json',runtime)
    return runtime


def verify_runtime(root,runtime):
    for name,digest in runtime['file_sha256'].items():
        if sha(root/name)!=digest:raise RuntimeError(f'Frozen runtime changed: {name}')
    for name,digest in runtime['system_library_sha256'].items():
        if sha(Path(name))!=digest:raise RuntimeError(f'System dependency changed: {name}')


def worker(root):
    plan=json.loads((root/'plan.json').read_text());project=Path(plan['project_root'])
    e2_runner.ROOT=project
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    stopped=False
    def interrupt(signum,frame):
        nonlocal stopped
        if not stopped:stopped=True;raise KeyboardInterrupt()
    signal.signal(signal.SIGTERM,interrupt);signal.signal(signal.SIGINT,interrupt)
    previous=json.loads((root/'progress.json').read_text()) if (root/'progress.json').exists() else {}
    status=previous|{'status':'preparing','pid':os.getpid(),'updated_at':now(),
        'started_at':previous.get('started_at',now()),'total_rounds':plan['rounds'],
        'total_simulations':plan['rounds']*3,'completed_rounds':0,'completed_simulations':0}
    completed=[];completed_modes=0;wall=[]
    def progress(state,**fields):
        status.update(fields);status.update(status=state,completed_rounds=len(completed),
             completed_simulations=completed_modes,updated_at=now())
        if wall:
            remaining=(plan['rounds']*3-completed_modes)*statistics.mean(wall)
            status['estimated_remaining_seconds']=remaining
            status['estimated_finish_at']=(datetime.now(timezone.utc)+timedelta(seconds=remaining)).isoformat()
        atomic(root/'progress.json',status)
    try:
        with locked(root/'batch.lock'),locked(project/'.cache/cmf/e2-batch.lock'):
            if previous.get('plan_sha256') not in (None,sha(root/'plan.json')):
                raise RuntimeError('Batch plan changed after launch')
            status['plan_sha256']=sha(root/'plan.json')
            for name,digest in plan['source_sha256'].items():
                if sha(root/name)!=digest:raise RuntimeError(f'Frozen source changed: {name}')
            progress('preparing')
            runtime=prepare(root,plan);verify_runtime(root,runtime)
            for index,seed in enumerate(plan['seeds'],1):
                verify_runtime(root,runtime)
                directory=root/f'round-{index:04d}';directory.mkdir(exist_ok=True)
                config=repetition_config(plan['config'],index,seed)
                config_file=directory/'config.json'
                if config_file.exists() and json.loads(config_file.read_text())!=config:raise RuntimeError('Round config changed')
                if not config_file.exists():atomic(config_file,config)
                config_hash=sha(config_file);mode_results={};paths={}
                for mode in MODES:
                    folder=directory/mode;folder.mkdir(exist_ok=True)
                    saved=checked_result(folder,config_hash)
                    if saved is None:
                        for retry in range(plan['max_attempts_per_launch']):
                            if shutil.disk_usage(root).free<plan['min_free_bytes']:
                                raise RuntimeError('Insufficient disk space; resume after freeing space. Existing results preserved.')
                            number=1
                            while (folder/f'attempt-{number:02d}').exists():number+=1
                            attempt=folder/f'attempt-{number:02d}';attempt.mkdir()
                            progress('running',current_round=index,current_seed=seed,current_mode=mode,current_attempt=number)
                            print(f'Round {index}/{plan["rounds"]} seed={seed} mode={mode} attempt={number}',flush=True)
                            try:
                                database=attempt/'db';database.mkdir()
                                ini=(Path(runtime['config'])).read_text()
                                ini,count=re.subn(r'(?m)^DB_DIR\s*=.*$',f'DB_DIR = {database}/',ini)
                                if count!=1:raise RuntimeError('Expected exactly one DB_DIR setting')
                                local_ini=attempt/'flexric.conf';local_ini.write_text(ini)
                                local_runtime=runtime|{'config':str(local_ini)}
                                e2_runner.run_e2(Path(runtime['scenario']),config_file,mode,attempt,
                                    lambda:frozen_environment(root),plan['timeout_s'],runtime=local_runtime)
                                result=analysis.simulation_metrics(attempt)
                                if any(result['metrics'][k] is None or not math.isfinite(result['metrics'][k]) for k in METRICS):
                                    raise RuntimeError('Missing/nonfinite metrics; seed must not be silently excluded')
                                states=validate_recovery(attempt)
                                archives=compress_artifacts(attempt)
                                saved={'seed':seed,'mode':mode,'attempt':attempt.name,'config_sha256':config_hash,
                                      'metrics':result['metrics'],'event_validation':states,'archives':archives,
                                      'wall_seconds':json.loads((attempt/'processes.json').read_text())['wall_seconds'],
                                      'file_sha256':{f.name:sha(f) for f in attempt.iterdir() if f.is_file() and f.suffix in ('.csv','.json')}}
                                saved['file_sha256'].update({item['archive']:item['archive_sha256'] for item in archives})
                                atomic(folder/'result.json',saved);break
                            except Exception as error:
                                atomic(attempt/'failure.json',{'error':str(error),'time':now()})
                                if retry+1==plan['max_attempts_per_launch']:raise
                                time.sleep(2)
                    mode_results[mode]=saved;paths[mode]=folder/saved['attempt']
                    completed_modes+=1;wall.append(saved['wall_seconds']);progress('running')
                validation=analysis.validate_runs(paths)
                repetition={'index':index,'seed':seed,'modes':mode_results,'validation':validation}
                atomic(directory/'result.json',repetition)
                completed.append(repetition);summarize(root,completed);progress('running',current_round=index)
            progress('complete',finished_at=now(),current_mode=None)
    except BaseException as error:
        traceback.print_exc()
        progress('interrupted' if isinstance(error,KeyboardInterrupt) else 'failed',last_error=str(error),stopped_at=now())
        return 1
    return 0


def launch(root):
    script=root/'sources/experiments/cmf/batch.py'
    with (root/'batch.log').open('a') as stream:
        process=subprocess.Popen([sys.executable,str(script),'_worker','--batch',str(root)],cwd=ROOT,
            stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
    print(json.dumps({'batch':str(root),'pid':process.pid,'progress':str(root/'progress.json')},indent=2))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    start=sub.add_parser('start');start.add_argument('--rounds',type=int,default=500)
    start.add_argument('--start-seed',type=int,default=10000)
    start.add_argument('--seed-step',type=int,default=5000003)
    start.add_argument('--config',type=Path,default=HERE/'config-calibrated.json')
    start.add_argument('--output',type=Path,default=ROOT/'results')
    start.add_argument('--jobs',type=int,default=4)
    start.add_argument('--min-free-gib',type=float,default=5.)
    start.add_argument('--max-attempts',type=int,default=2)
    for name in ('resume','status','_worker'):
        item=sub.add_parser(name);item.add_argument('--batch',type=Path,required=True)
    args=parser.parse_args()
    if args.command=='_worker':raise SystemExit(worker(args.batch.resolve()))
    if args.command=='status':
        print((args.batch/'progress.json').read_text());return
    if args.command=='resume':
        root=args.batch.resolve()
        with locked(root/'batch.lock'):pass
        launch(root);return
    sequence=seeds(args.start_seed,args.rounds,args.seed_step)
    config=json.loads(args.config.read_text())
    if args.max_attempts<1 or args.jobs<1 or args.min_free_gib<1:parser.error('Invalid resource/retry limits')
    if not 0<=config['warmup_s']<config['duration_s']:parser.error('Invalid simulation duration')
    root=new_experiment(args.output,'repeated-e2-experiment',f'{args.rounds}-paired-rounds')
    captured=root/'sources/experiments/cmf'
    for source in HERE.rglob('*'):
        if source.is_file() and source.suffix in ('.py','.cc','.c','.h','.hpp','.cmake','.json','.txt') and '__pycache__' not in source.parts:
            target=captured/source.relative_to(HERE);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,target)
    sources={str(f.relative_to(root)):sha(f) for f in captured.rglob('*') if f.is_file()}
    plan={'rounds':args.rounds,'modes':list(MODES),'seeds':sequence,'config':config,
          'project_root':str(ROOT),'jobs':args.jobs,'timeout_s':1800,
          'max_attempts_per_launch':args.max_attempts,'min_free_bytes':int(args.min_free_gib*1024**3),
          'seed_step':args.seed_step,'source_sha256':sources,'config_source':str(args.config.resolve()),
          'design':'Fixed calibrated model; distinct seeds per round, same exogenous demand across three modes; no retuning',
          'statistics':'Descriptive estimates and paired differences use complete rounds only; no seed is skipped on failure'}
    atomic(root/'plan.json',plan)
    atomic(root/'progress.json',{'status':'queued','total_rounds':args.rounds,'total_simulations':args.rounds*3,
                               'completed_rounds':0,'completed_simulations':0,'started_at':now()})
    launch(root)

if __name__=='__main__':main()
