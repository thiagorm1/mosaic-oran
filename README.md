# Mosaic O-RAN

Bancada de pesquisa para estudar mitigação de conflitos entre xApps MRO e MLB em uma rede O-RAN simulada. O projeto integra ns-3, FlexRIC e uma implementação experimental de CMF baseada no artigo de Adamczyk e Kliks, *Conflict Mitigation Framework and Conflict Detection in O-RAN Near-RT RIC* (DOI: 10.1109/MCOM.018.2200752).

## Arquitetura

```text
                   métricas KPM                       decisões RC
ns-3 / RAN + agente E2 ───────────► FlexRIC / Near-RT RIC ───────────► RAN
                                          ▲        │
                                          │        ▼
                                    xApps MRO e MLB
                                          │
                              CMF: detecção e prioridades
```

O cenário de sistema simula células, usuários, mobilidade, tráfego e indicadores de rede. Os xApps MRO e MLB propõem parâmetros de mobilidade e balanceamento; o CMF detecta conflitos diretos e indiretos e aplica a prioridade configurada. No backend `e2`, métricas e controles passam pelo FlexRIC, por dois processos xApp e pelo agente E2. O perfil RC usado é experimental e específico desta bancada. Também há um backend interno, em que os controladores executam no próprio simulador.

O código em [experiments/cmf](experiments/cmf/README.md) contém o cenário, os controladores, a integração E2, a análise, os testes e os executores de simulações e lotes. [scripts](scripts) reúne comandos de compilação e testes. Resultados, logs, dependências baixadas e artefatos compilados permanecem locais e não são versionados.

## Instalação

Use Linux e instale as dependências descritas no [guia de instalação](Guia%20de%20Instalação%20e%20Replicação.md). Consulte também [INSTALLACAO.md](INSTALLACAO.md) para as versões usadas e as adaptações desta bancada. O script de compilação pressupõe que os fontes externos e suas dependências já foram baixados nos diretórios indicados nesses documentos; ele não faz o download deles.

```bash
bash scripts/build.sh
```

Para testar a comunicação E2 básica, execute em dois terminais, a partir da raiz:

```bash
# Terminal 1
bash scripts/run-ric.sh
```

```bash
# Terminal 2
bash scripts/run-scenario.sh --simTime=1 --N_MmWaveEnbNodes=1 --N_Ues=1
```

## Fluxo de experimentação

1. Prepare e compile as dependências. Consulte o [guia do experimento](experiments/cmf/README.md) para opções e hipóteses.
2. Reanalise os dados publicados ou execute uma nova simulação:

   ```bash
   python3 experiments/cmf/run.py reference
   python3 experiments/cmf/run.py simulate --backend e2 \
     --config experiments/cmf/config-calibrated.json --name artigo-calibrado
   ```

3. Para um lote pareado de 500 rodadas, inicie e acompanhe em outro terminal:

   ```bash
   python3 experiments/cmf/batch.py start --rounds 500 --start-seed 10000
   python3 experiments/cmf/monitor.py
   ```

   Cada rodada executa os três modos com a mesma semente. O lote roda em segundo plano; `Ctrl+C` no monitor não o interrompe. Em caso de interrupção, retome usando `python3 experiments/cmf/batch.py resume --batch results/<data-hora>`.
4. Consulte `results/<data-hora>/` para configurações, logs, métricas, validações e relatórios. As médias de lote consideram rodadas completas e pareadas.

Execute os testes com `bash scripts/test-cmf.sh`. Os testes E2 adicionais dependem do FlexRIC compilado.

O perfil calibrado foi ajustado aos agregados publicados e não constitui reprodução independente. O simulador original não foi disponibilizado integralmente; por isso, o modelo incorpora hipóteses e apresenta diferenças numéricas. A satisfação exibida pelo monitor considera chamadas admitidas. As definições dos indicadores, limitações, configurações e procedimentos de validação estão em [experiments/cmf/README.md](experiments/cmf/README.md) e [VALIDACAO.md](experiments/cmf/VALIDACAO.md).
