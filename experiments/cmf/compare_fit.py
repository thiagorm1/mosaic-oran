#!/usr/bin/env python3
"""Compare actual external E2 outcomes, the original run and held-out calibration."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from fit import score, TARGETS, COUNTS, MODES


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fit',required=True,type=Path)
    p.add_argument('--e2',required=True,type=Path)
    p.add_argument('--baseline',required=True,type=Path)
    a=p.parse_args()
    actual=json.loads((a.e2/'summary.json').read_text())['runs']
    original=json.loads((a.baseline/'summary.json').read_text())['runs']
    fits=json.loads((a.fit/'runs.json').read_text())
    selection=json.loads((a.fit/'selection.json').read_text())
    reserved={m:{} for m in MODES}
    for mode in MODES:
        group=[r for r in fits if r['label']=='held-out' and r['mode']==mode]
        for key in TARGETS[mode]:
            values=[r['metrics'][key] for r in group]
            reserved[mode][key]={'n':len(values),'mean':statistics.mean(values),'sd':statistics.stdev(values) if len(values)>1 else None,
                                 'min':min(values),'max':max(values)}
    oldscore=statistics.mean(score(original[m]['metrics'],m)[0] for m in MODES)
    newscore=statistics.mean(score(actual[m]['metrics'],m)[0] for m in MODES)
    artifact={'type':'calibrated-model-comparison-not-independent-reproduction',
        'training_selection':selection,'reserved_descriptive':reserved,
        'original_joint_score':oldscore,'external_e2_joint_score':newscore,
        'score_reduction_percent':100*(1-newscore/oldscore),
        'source_sha256':{str(path):hashlib.sha256(path.read_bytes()).hexdigest() for path in
                        (a.e2/'summary.json',a.baseline/'summary.json',a.fit/'runs.json',Path(__file__))}}
    (a.e2/'calibration-comparison.json').write_text(json.dumps(artifact,indent=2)+'\n')
    keys=list(TARGETS['disabled'])
    labels={'user_satisfaction':'Satisfação entre admitidas','handovers':'Handovers','ping_pong_handovers':'Ping-pong',
            'radio_link_failures':'RLF','call_blockages':'Bloqueios','base_station_load':'Carga média'}
    def fmt(key,value):return f'{value:,.0f}'.replace(',','.') if key in COUNTS else f'{100*value:.2f}%'
    lines=['# Comparação do perfil calibrado com execução E2','',
           'Resultados produzidos pelo modelo e auditados no transporte E2. Perfil ajustado aos agregados publicados; não é reprodução independente.',
           f'Erro conjunto original: {oldscore:.6f}. Erro conjunto E2 calibrado: {newscore:.6f}. Redução descritiva: {100*(1-newscore/oldscore):.2f}%.',
           'Cada célula da tabela contém resultado E2 / artigo. A satisfação usa a definição entre chamadas admitidas, ainda não confirmada como equivalente à dos autores.','',
           '| Indicador | Sem CMF | Prioridade MRO | Prioridade MLB |','|---|---:|---:|---:|']
    for key in keys:lines.append('| '+labels[key]+' | '+' | '.join(fmt(key,actual[m]['metrics'][key])+' / '+fmt(key,TARGETS[m][key]) for m in MODES)+' |')
    lines += ['','As sementes reservadas são resumidas em calibration-comparison.json; não foram usadas para selecionar o perfil.',
              'A versão original e todas as hipóteses testadas foram preservadas. Configuração e fontes constam da proveniência de cada estudo.',
              'Todos os indicadores provêm dos eventos e amostras salvos pelo simulador; suas definições constam de metadata.json.']
    (a.e2/'calibration-comparison.md').write_text('\n'.join(lines)+'\n')
    fig,axes=plt.subplots(2,3,figsize=(15,9),layout='constrained')
    for ax,key in zip(axes.flat,keys):
        scale=1 if key in COUNTS else 100
        x=list(range(3));width=.25
        ax.bar([i-width for i in x],[TARGETS[m][key]*scale for m in MODES],width,label='Artigo',color='#727a85')
        ax.bar(x,[original[m]['metrics'][key]*scale for m in MODES],width,label='Original LoS',color='#c9dbee')
        bars=ax.bar([i+width for i in x],[actual[m]['metrics'][key]*scale for m in MODES],width,label='Calibrado E2',color='#2877b4')
        ax.bar_label(bars,fmt='%.0f' if key in COUNTS else '%.1f',fontsize=8,padding=2)
        ax.set_xticks(x,['Sem CMF','MRO','MLB']);ax.set_title(labels[key]+(' (%)' if key not in COUNTS else ''))
        ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True);ax.margins(y=.15)
    handles,names=axes.flat[0].get_legend_handles_labels()
    fig.legend(handles,names,loc='lower center',bbox_to_anchor=(.5,-.02),ncol=3)
    fig.suptitle('Modelo calibrado: comparação dos resultados reais E2 com o artigo\nCalibração a agregados; satisfação ainda depende da equivalência das definições',fontsize=12)
    for extension in ('png','svg'):fig.savefig(a.e2/f'calibration-comparison.{extension}',dpi=160,bbox_inches='tight')
    plt.close(fig)
    print(a.e2/'calibration-comparison.md')

if __name__=='__main__':main()
