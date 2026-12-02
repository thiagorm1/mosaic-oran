#!/usr/bin/env python3
"""Plot individual seed outcomes and means without inference or fitted targets."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('experiment',type=Path)
    args=parser.parse_args();root=args.experiment.resolve()
    with (root/'runs.csv').open() as stream:rows=list(csv.DictReader(stream))
    cases=list(dict.fromkeys(r['variant'] for r in rows))
    target=json.loads((Path(__file__).parent/'figure6.json').read_text())['modes']['disabled']
    metrics=[('handovers','Handovers'),('ping_pong_handovers','Ping-pong'),
             ('radio_link_failures','RLF'),('call_blockages','Bloqueios'),
             ('base_station_load','Carga (%)'),('user_satisfaction','Satisfação entre admitidos (%)')]
    fig,axes=plt.subplots(2,3,figsize=(17,10),layout='constrained')
    for ax,(key,label) in zip(axes.flat,metrics):
        scale=100 if key in ('base_station_load','user_satisfaction') else 1
        for index,case in enumerate(cases):
            values=[float(r[key])*scale for r in rows if r['variant']==case and r[key] not in ('','None')]
            positions=[index+.12*(j-(len(values)-1)/2) for j in range(len(values))]
            ax.scatter(positions,values,color='#2764ad',s=28,label='Sementes' if index==0 else None,zorder=3)
            if values:ax.scatter(index,sum(values)/len(values),marker='_',s=250,color='black',label='Média' if index==0 else None,zorder=4)
        ax.axhline(target[key]*scale,color='#bf4238',ls='--',label='Artigo (sem CMF)')
        ax.set_xticks(range(len(cases)),cases,rotation=35,ha='right',fontsize=8)
        ax.set_title(label);ax.grid(axis='y',alpha=.25);ax.legend(fontsize=7)
    fig.suptitle('Sensibilidade exploratória — cenário sem CMF\nPontos: sementes individuais; satisfação tem definição ainda não equivalente ao artigo',fontsize=13)
    for extension in ('png','svg'):fig.savefig(root/f'sensitivity.{extension}',dpi=160)
    plt.close(fig)
    (root/'plot-provenance.json').write_text(json.dumps({
        'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'data_sha256':hashlib.sha256((root/'runs.csv').read_bytes()).hexdigest()},indent=2)+'\n')
    print(root/'sensitivity.png')

if __name__=='__main__':main()
