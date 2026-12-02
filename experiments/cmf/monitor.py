#!/usr/bin/env python3
"""Read-only terminal monitor for repeated ns-3/FlexRIC E2 experiments."""
import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import time
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[2]
MODES=('disabled','prioritize_mro','prioritize_mlb')
LABELS={'disabled':'Sem CMF','prioritize_mro':'Prioridade MRO','prioritize_mlb':'Prioridade MLB'}
EVENTS=(('handover','HO'),('ping_pong_handover','Ping-pong'),
        ('radio_link_failure','RLF'),('call_blockage','Bloqueios'))


def read_json(path,default=None):
    try:return json.loads(path.read_text())
    except (FileNotFoundError,json.JSONDecodeError):return default


def worker_alive(status,batch):
    try:
        command=Path(f'/proc/{int(status["pid"])}/cmdline').read_bytes()
        return b'batch.py' in command and str(batch.resolve()).encode() in command
    except (KeyError,OSError,ValueError):return False


def latest_batch(results):
    folders=[p.parent for p in results.glob('*/progress.json')
             if (p.parent/'plan.json').exists()]
    folders.sort(key=lambda p:p.name,reverse=True)
    for folder in folders:
        state=read_json(folder/'progress.json',{})
        if state.get('status') in ('running','preparing','queued') and worker_alive(state,folder):return folder
    if folders:return folders[0]
    raise ValueError(f'Nenhum lote encontrado em {results}')


class LiveCSV:
    """Consume complete lines only, preserving a producer's partial trailing row."""
    def __init__(self,path):
        self.path=path;self.identity=None;self.offset=0;self.pending=b'';self.columns=None

    def poll(self):
        try:
            stat=self.path.stat();identity=(stat.st_dev,stat.st_ino)
            reset=identity!=self.identity or stat.st_size<self.offset
            if reset:
                self.identity=identity;self.offset=0;self.pending=b'';self.columns=None
            with self.path.open('rb') as stream:
                stream.seek(self.offset);data=stream.read();self.offset=stream.tell()
        except FileNotFoundError:return [],False
        lines=(self.pending+data).split(b'\n');self.pending=lines.pop()
        rows=[]
        for line in lines:
            if not line.strip():continue
            try:values=next(csv.reader([line.decode('utf-8').rstrip('\r')]))
            except (UnicodeDecodeError,csv.Error):continue
            if self.columns is None:self.columns=values;continue
            if len(values)==len(self.columns):rows.append(dict(zip(self.columns,values)))
        return rows,reset


def number(value,percent=False):
    try:
        value=float(value)
        if not math.isfinite(value):return '—'
        return (f'{100*value:.2f}%' if percent else f'{value:,.1f}').replace(',','X').replace('.',',').replace('X','.')
    except (TypeError,ValueError):return '—'


def duration(seconds):
    try:seconds=max(0,int(float(seconds)))
    except (TypeError,ValueError):return '—'
    hours,rest=divmod(seconds,3600);minutes,seconds=divmod(rest,60)
    return f'{hours:02d}h {minutes:02d}m {seconds:02d}s'


def simulated_time(path,fallback=0):
    try:
        with path.open('rb') as stream:
            stream.seek(0,2);size=stream.tell();stream.seek(max(0,size-65536))
            text=stream.read().decode('utf-8',errors='replace')
        matches=re.findall(r'\[CMF-E2\] Snapshot time_us=(\d+)',text)
        return int(matches[-1])/1e6 if matches else fallback
    except FileNotFoundError:return fallback


def metric_table(values,heading):
    lines=[heading,
           f'{"Modo":<15} {"HO":>10} {"Ping-pong":>10} {"RLF":>8} {"Bloqueios":>10} {"Carga":>9} {"Satisf.¹":>10}',
           '-'*79]
    for mode in MODES:
        row=values.get(mode,{})
        lines.append(f'{LABELS[mode]:<15} {number(row.get("handovers")):>10} '
                     f'{number(row.get("ping_pong_handovers")):>10} {number(row.get("radio_link_failures")):>8} '
                     f'{number(row.get("call_blockages")):>10} {number(row.get("base_station_load"),True):>9} '
                     f'{number(row.get("user_satisfaction"),True):>10}')
    return lines


class Monitor:
    def __init__(self,batch):
        self.batch=batch.resolve();self.key=None;self.latest={};self.counts=Counter()
        self.events=None;self.kpis=None;self.attempt=None;self.config={};self.last_round=0;self.round_result={}

    def snapshot(self,details=True,compact=False):
        status=read_json(self.batch/'progress.json',{})
        if not status:return ['Aguardando progress.json...'],status
        total=status.get('total_rounds',0);complete=status.get('completed_rounds',0)
        modes_done=status.get('completed_simulations',0);state=status.get('status','desconhecido')
        now=datetime.now(timezone.utc)
        try:elapsed=(now-datetime.fromisoformat(status['started_at'])).total_seconds()
        except (KeyError,ValueError):elapsed=0
        progress=complete/total if total else 0
        bar='#'*int(30*progress)+'-'*(30-int(30*progress))
        mode=status.get('current_mode');index=status.get('current_round');attempt=status.get('current_attempt',1)
        lines=['MONITOR DO LOTE ns-3 / FlexRIC / E2',str(self.batch),
               f'Estado: {state.upper()}   [{bar}] {100*progress:.2f}%',
               f'Rodadas completas: {complete}/{total}   Simulações validadas: {modes_done}/{status.get("total_simulations",0)}',
               f'Tempo decorrido: {duration(elapsed)}   Restante estimado: {duration(status.get("estimated_remaining_seconds"))}']
        if status.get('estimated_finish_at'):
            try:
                finish=datetime.fromisoformat(status['estimated_finish_at']).astimezone(ZoneInfo('America/Belem'))
                lines.append('Previsão de término: '+finish.strftime('%d/%m/%Y %H:%M:%S')+' (Belém)')
            except ValueError:pass
        if state in ('running','preparing') and not worker_alive(status,self.batch):
            lines.append('ATENÇÃO: processo do lote ausente; consulte batch.log e o comando de retomada.')
        lines.append('')
        if mode in MODES and index:
            key=(index,mode,attempt)
            if key!=self.key:
                self.key=key;self.latest={};self.counts=Counter()
                self.config=read_json(self.batch/f'round-{index:04d}'/'config.json',{})
                self.attempt=self.batch/f'round-{index:04d}'/mode/f'attempt-{attempt:02d}'
                self.events=LiveCSV(self.attempt/'events.csv');self.kpis=LiveCSV(self.attempt/'kpis.csv')
            rows,reset=self.kpis.poll()
            if reset:self.latest={}
            for row in rows:self.latest=row
            rows,reset=self.events.poll()
            if reset:self.counts=Counter()
            warmup=self.config.get('warmup_s',150);length=self.config.get('duration_s',1000)
            for row in rows:
                try:t=float(row['time'])
                except (KeyError,ValueError):continue
                if warmup<=t<=length:self.counts[row.get('event')]+=1
            sample=float(self.latest.get('time',0))
            live=simulated_time(self.attempt/'run.log',sample)
            lines += [f'RODADA ATUAL: {index}/{total} | {LABELS[mode]} | semente {status.get("current_seed")} | tentativa {attempt}',
                      f'Tempo simulado observado: {live:.1f}/{length:g} s  ({100*live/length:.1f}%) | aquecimento: {warmup:g} s']
            try:
                wall=time.time()-(self.attempt/'flexric.conf').stat().st_mtime
                if wall>0 and live>0:lines.append(f'Velocidade média desta simulação: {live/wall:.1f}x tempo real | duração real: {duration(wall)}')
            except FileNotFoundError:pass
            lines.append('Eventos PARCIAIS após o aquecimento: '+' | '.join(f'{label}: {self.counts[event]:,}'.replace(',','.') for event,label in EVENTS))
            if self.latest:
                lines += [f'Última amostra KPI gravada: t={sample:g} s | Carga: {number(self.latest.get("base_station_load"),True)} | Satisfação¹: {number(self.latest.get("user_satisfaction"),True)}',
                          f'Usuários conectados/oferecidos: {self.latest.get("active_users","—")}/{self.latest.get("offered_users","—")}']
            else:lines.append('Aguardando as primeiras amostras KPI gravadas...')
            lines.append('')
        summary=read_json(self.batch/'summary.json',{})
        n=summary.get('completed_rounds',0)
        if n:
            means={m:{k:v.get('mean') for k,v in summary.get('descriptive',{}).get(m,{}).items()} for m in MODES}
            lines+=metric_table(means,f'MÉDIAS ACUMULADAS — {n} rodadas completas e pareadas')
        else:lines.append('MÉDIAS ACUMULADAS: aguardando a primeira rodada completa nos três modos.')
        if complete and details:
            if self.last_round!=complete:
                self.round_result=read_json(self.batch/f'round-{complete:04d}'/'result.json',{})
                if self.round_result:self.last_round=complete
            if self.round_result:
                values={m:r['metrics'] for m,r in self.round_result.get('modes',{}).items()}
                lines+=['']+metric_table(values,f'ÚLTIMA RODADA COMPLETA — {complete}, semente {self.round_result.get("seed")}')
        if status.get('last_error'):lines+=['','Erro registrado: '+str(status['last_error'])]
        lines+=['','¹ Satisfação entre chamadas admitidas. Dados atuais são parciais e podem atrasar pelo buffer de gravação.',
                'Ctrl+C fecha somente este monitor; o lote continua em segundo plano.']
        if compact:
            lines=[line for line in lines if line!=str(self.batch)]
            for i,line in enumerate(lines):
                line=line.replace('RODADA ATUAL:','RODADA').replace(' | semente ',' | seed ')
                line=line.replace('Tempo simulado observado:','Tempo simulado:')
                line=line.replace('Velocidade média desta simulação:','Velocidade:').replace(' tempo real | duração real:',' | duração:')
                line=line.replace('Eventos PARCIAIS após o aquecimento:','Parciais pós-aquec.:').replace('Ping-pong:','PP:').replace('Bloqueios:','Bloq.:')
                line=line.replace('Última amostra KPI gravada: t=','KPI t=').replace('Satisfação¹:','Sat.¹:')
                if line.startswith('¹ Satisfação'):line='Dados atuais parciais, sujeitos a buffer. ¹ Satisfação entre admitidas.'
                if line.startswith('Ctrl+C'):line='Ctrl+C fecha o painel; o lote continua em segundo plano.'
                lines[i]=line
        return lines,status


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--batch',type=Path)
    parser.add_argument('--interval',type=float,default=2.)
    parser.add_argument('--details',action='store_true',help='Also show the latest completed round')
    parser.add_argument('--once',action='store_true',help='Print one snapshot without clearing the terminal')
    args=parser.parse_args()
    if args.interval<.5:parser.error('Use um intervalo de pelo menos 0,5 segundo')
    batch=args.batch or latest_batch(ROOT/'results')
    monitor=Monitor(batch)
    interactive=sys.stdout.isatty() and not args.once
    if interactive:print('\033[?1049h\033[?25l',end='',flush=True)
    try:
        while True:
            size=shutil.get_terminal_size(fallback=(100,40))
            compact=interactive and size.lines<34
            lines,status=monitor.snapshot(details=args.details or args.once or size.lines>=36,compact=compact)
            if interactive:print('\033[H\033[2J',end='')
            print('\n'.join(lines),flush=True)
            if args.once:break
            time.sleep(args.interval)
    except KeyboardInterrupt:pass
    finally:
        if interactive:print('\033[?25h\033[?1049l',end='',flush=True)

if __name__=='__main__':main()
