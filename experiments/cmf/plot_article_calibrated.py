#!/usr/bin/env python3
"""Plot measured calibrated E2 results against published Figure 6 values."""
import argparse
import hashlib
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

HERE=Path(__file__).resolve().parent
MODES=('disabled','prioritize_mro','prioritize_mlb')
NAMES=('Sem CMF','Prioridade MRO','Prioridade MLB')
METRICS=(('handovers','Handovers','Eventos'),
         ('ping_pong_handovers','Handovers ping-pong','Eventos'),
         ('radio_link_failures','Falhas de rádio (RLF)','Eventos'),
         ('call_blockages','Chamadas bloqueadas','Eventos'),
         ('base_station_load','Carga média das estações','%'),
         ('user_satisfaction','Satisfação dos usuários¹','%'))
COLORS=('#687487','#087f8c')


def number(value,percent=False):
    return f'{value:.2f}'.replace('.',',') if percent else f'{value:,.0f}'.replace(',','.')


def draw(ax,key,title,unit,actual,targets):
    scale=100 if unit=='%' else 1
    groups=range(3);width=.36
    for offset,label,color,values in (
        (-width/2,'Artigo',COLORS[0],[targets[m][key]*scale for m in MODES]),
        (width/2,'Calibrado — E2',COLORS[1],[actual[m]['metrics'][key]*scale for m in MODES])):
        bars=ax.bar([i+offset for i in groups],values,width,label=label,color=color,zorder=3)
        ax.bar_label(bars,labels=[number(v,unit=='%') for v in values],padding=4,fontsize=9)
    ax.set_xticks(list(groups),NAMES,fontsize=9)
    ax.set_title(title,fontsize=12,pad=14)
    ax.set_ylabel(unit,fontsize=10)
    ax.set_ylim(0,105 if unit=='%' else max(targets[m][key] for m in MODES)*1.22)
    if unit!='%':
        maximum=max([targets[m][key] for m in MODES]+[actual[m]['metrics'][key] for m in MODES])
        ax.set_ylim(0,maximum*1.22)
    ax.grid(axis='y',alpha=.2,zorder=0);ax.set_axisbelow(True)
    ax.spines[['top','right']].set_visible(False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,required=True)
    args=parser.parse_args();root=args.input.resolve()
    data=root/'summary.json';reference=HERE/'figure6.json'
    actual=json.loads(data.read_text())['runs']
    targets=json.loads(reference.read_text())['modes']
    if set(MODES)-set(actual):raise ValueError('The calibrated execution must include all three modes')
    output=root/'graficos-artigo-calibrado';output.mkdir(exist_ok=True)
    plt.rcParams.update({'font.family':'DejaVu Sans','axes.titlesize':12,'savefig.facecolor':'white'})
    fig,axes=plt.subplots(2,3,figsize=(17,10))
    for ax,metric in zip(axes.flat,METRICS):draw(ax,*metric,actual,targets)
    handles,labels=axes.flat[0].get_legend_handles_labels()
    fig.suptitle('Artigo × perfil calibrado com FlexRIC/E2',fontsize=18,y=.975)
    fig.legend(handles,labels,loc='lower center',bbox_to_anchor=(.5,.04),ncol=2,frameon=False,fontsize=12)
    fig.text(.5,.015,'¹ No calibrado, satisfação considera chamadas admitidas; equivalência da definição com o artigo ainda pendente.',ha='center',fontsize=10,color='#485467')
    fig.tight_layout(rect=[0,.105,1,.94],h_pad=3,w_pad=2)
    for ext in ('png','svg'):fig.savefig(output/f'comparacao-completa.{ext}',dpi=180,bbox_inches='tight')
    plt.close(fig)
    for key,title,unit in METRICS:
        fig,ax=plt.subplots(figsize=(8,5.4))
        draw(ax,key,title,unit,actual,targets)
        handles,labels=ax.get_legend_handles_labels()
        fig.legend(handles,labels,loc='lower center',bbox_to_anchor=(.5,.035),ncol=2,frameon=False,fontsize=10)
        footnote='¹ Calibrado: satisfação entre chamadas admitidas; definição do artigo ainda não confirmada.' if key=='user_satisfaction' else '19 células · 380 usuários · 1.000 s · aquecimento de 150 s'
        fig.text(.5,.012,footnote,ha='center',fontsize=8,color='#485467')
        fig.tight_layout(rect=[0,.14,1,.98])
        for ext in ('png','svg'):fig.savefig(output/f'{key}.{ext}',dpi=180,bbox_inches='tight')
        plt.close(fig)
    (output/'provenance.json').write_text(json.dumps({
        'calibrated_experiment':str(root),
        'calibrated_sha256':hashlib.sha256(data.read_bytes()).hexdigest(),
        'reference_sha256':hashlib.sha256(reference.read_bytes()).hexdigest(),
        'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'display':'Actual calibrated values and published Figure 6; no normalization or error bars',
        'matplotlib':matplotlib.__version__},indent=2)+'\n')
    print(output/'comparacao-completa.png')

if __name__=='__main__':main()
