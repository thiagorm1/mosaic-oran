# Experimento CMF: MRO e MLB no Orange-Nuclear

Base: **Conflict Mitigation Framework and Conflict Detection in O-RAN Near-RT
RIC**, Adamczyk e Kliks, IEEE Communications Magazine, dezembro de 2023,
DOI `10.1109/MCOM.018.2200752`.

## Alcance

Há dois caminhos independentes:

1. **Reanálise dos dados publicados**: lê os CSVs dos autores, descarta o
   aquecimento e recalcula os seis indicadores da Figura 6. Não é uma nova simulação.
2. **Nova simulação ns-3**: implementa cenário, tabelas MRO/MLB, detecção DCD/ICD
   e resolução por prioridades. É uma adaptação de sistema, com hipóteses
   explícitas, não uma reprodução numérica exata do simulador original.

O backend `internal` executa os controladores dentro do ns-3. O novo backend
`--backend e2` inicia o FlexRIC, dois processos xApp (MRO e MLB) e o agente E2.
O CMF intercepta controles no RIC antes do encaminhamento à RAN. As métricas
viajam em KPM e os controles em um perfil RC experimental (estilo 255), com
CIO, histerese e TTT. Esse perfil é específico desta bancada; não demonstra
interoperabilidade com agentes RC de terceiros.

A falha intermitente de confirmação E2 foi corrigida no recebimento de eventos
do RIC. A validação passou nos três modos, com 19 células, 380 usuários e
1.000 s simulados; consulte `VALIDACAO.md`. O modelo de rádio continua sendo
uma adaptação de sistema e seus números ainda diferem dos publicados.

Fonte: <https://github.com/czezy/O-RAN_CMF_CM2023>, commit
`52a2e771591a4ff4a789c67a2093a45a1567f283`. O suplemento contém configuração,
exemplos de mensagens e dados brutos; não inclui código do simulador, semente
ou todos os detalhes dos algoritmos. Cada relatório registra hashes dos dados,
das fontes, da configuração e o commit do ns-3.

## Executar

Da raiz do projeto, após a instalação Orange-Nuclear:

```bash
# Recalcular os resultados dos autores (baixa o suplemento se necessário)
python3 experiments/cmf/run.py reference

# Nova simulação completa: 3 modos, 19 células, 380 usuários, 1000 s
python3 experiments/cmf/run.py simulate --name minha-execucao

# Teste integrado com RIC e xApps externos
python3 experiments/cmf/run.py simulate --backend e2 --duration 12 --warmup 2 \
  --users 20 --name teste-e2

# Teste curto dos componentes
python3 experiments/cmf/run.py simulate --duration 12 --warmup 2 --users 20 \
  --name teste-curto

# Sensibilidade à hipótese de propagação LoS
python3 experiments/cmf/run.py simulate --channel-condition los \
  --name minha-execucao-los

# Regerar relatórios a partir dos dados salvos, sem nova simulação
python3 experiments/cmf/run.py report --input results/2026-11-25_10-30-00
```

Outras opções: `--seed`, `--rng-run`, `--modes`,
`--arrival-distribution poisson|normal`, `--jobs`, `--timeout`, `--no-plot`.
Cada execução cria automaticamente `results/AAAA-MM-DD_HH-MM-SS/`, usando o
fuso `America/Belem`. O nome informado com `--name`, o tipo e a data ficam em
`experiment.json`. A pasta reúne os dados dos três modos, configuração, logs,
relatórios e gráficos. Execuções no mesmo segundo recebem sufixos `_02`, `_03`,
sem sobrescrever resultados. `--output` altera a pasta raiz dos resultados;
`report --input` recebe a pasta de uma execução e atualiza seus relatórios.
Os gráficos dependem de
Matplotlib; `--no-plot` mantém os relatórios sem essa dependência.

## Calibração exploratória

```bash
python3 experiments/cmf/calibrate.py
# Após concluir, gerar os gráficos das sementes e médias:
python3 experiments/cmf/plot_calibration.py results/<data-hora>
```

Executa o cenário **sem CMF**, com 19 células, 380 usuários, 1.000 s e
150 s de aquecimento, para três sementes (2023, 2024 e 2025). O backend é
interno para isolar rádio e tráfego; não é uma nova validação do transporte E2.
A configuração padrão do projeto não é alterada.

As sete hipóteses são: LoS original; UMa probabilístico; LoS com sombreamento;
persistência de RLF de 2 s; limiar SINR de RLF de -10 dB; uma camada espacial
efetiva (hipótese de rank 1, sem mudar a configuração de antenas 2x2 publicada);
e intervalos de chamadas normais. Cada variante muda somente uma hipótese
em relação ao LoS. São sensibilidades de aspectos não completamente publicados,
sem alterar potência, sensibilidade de -80 dBm ou outros valores explícitos.

`--variants baseline-los shadowing-los`, `--seeds 2023 2024 2025`, `--duration`
e `--warmup` permitem restringir o estudo. O plano completo é salvo antes da
execução em `results/<data-hora>/plan.json`. Configurações, logs e dados de cada
caso ficam em `<hipótese>/seed-<semente>/`. `report.md`, `runs.csv` e
`summary.json` preservam todos os casos, médias, desvios entre sementes,
mínimos, máximos e dados individuais. A unidade de repetição é a semente;
amostras temporais não são tratadas como repetições independentes.

Não há ajuste automático aos valores da Figura 6 nem escolha automática de
uma hipótese vencedora. A satisfação entre admitidos e a satisfação sobre
chamadas oferecidas são mantidas separadas. Três sementes constituem um estudo
exploratório, sem demonstrar equivalência ou significância estatística.

Toda nova execução também produz:

- `diagnostics.csv`: cobertura dos usuários, quantidade conectada/oferecida,
  conexões abaixo dos limiares, carga bruta e células saturadas por amostra.
- `radio-events.csv`: causas de bloqueios (`no_coverage`, `no_capacity`) e de
  RLF (`coverage`, `sinr`, `coverage_and_sinr`).

Esses registros não mudam as decisões do simulador. Os totais de causas são
conferidos contra os eventos originais na mesma janela de medição.

## Ajuste conjunto aos agregados da Figura 6

```bash
python3 experiments/cmf/fit.py
```

Esse procedimento é uma **calibração supervisionada pelos resultados publicados**,
não uma reprodução independente. O plano é salvo antes da busca. A triagem usa
600 s com aquecimento de 150 s e somente o modo sem CMF; contagens são
normalizadas pela exposição apenas para ordenar candidatos. Os CSVs conservam
os eventos reais. Os dois melhores candidatos são executados por 1.000 s nos
três modos com semente 2023. A escolha usa o erro conjunto de todos os 18
valores. As sementes 2024 e 2025 são avaliadas depois, sem novo ajuste.

A função de erro é a média dos quadrados dos logaritmos das razões observado /
publicado, com peso igual por indicador. Contagens usam pseudocontagem 1;
razões usam epsilon 1e-6. Os resultados completos e cada parcela do erro ficam
em `runs.json`. Nenhum indicador ausente é descartado para favorecer um candidato.

Hipóteses opcionais novas, cujos padrões mantêm o comportamento anterior:

- `planning_margins_in_signal=true`: subtrai as margens de desvanecimento lento
  e interferência de cada amostra instantânea. Com `false`, essas duas margens
  são tratadas como reservas de planejamento, sem atenuação instantânea fixa.
  Os números publicados permanecem na configuração; essa interpretação é uma
  hipótese adicional e não está confirmada pelos autores.
- `handover_admission=capacity`: exige PRBs livres para handover. `coverage`
  permite sobrecarga por handover; o modelo calcula a redução da taxa pela
  partilha de recursos. A admissão de novas chamadas ainda exige PRBs livres.
- `recover_after_rlf=false`: mantém a chamada perdida até sua próxima tentativa.
  Com `true`, tenta restabelecer a chamada em curso a cada `recovery_retry_s`
  (padrão 1 s), até seu término. Uma recuperação não acrescenta tentativa,
  bloqueio ou handover aos indicadores publicados. É registrada separadamente
  como `connection_recovered` e sua sequência de estados é validada.

A busca combina essas hipóteses com rank efetivo de uma ou duas camadas e
refina cadência de controle, gap de eficiência, sombreamento e persistência de
RLF. Potência, sensibilidade, largura de banda, mobilidade, geometria, perfis
e tabelas de controle publicados são mantidos. A configuração padrão do
projeto não é substituída: o perfil escolhido fica em `selected-config.json`
na pasta datada do estudo. Para avaliá-lo em E2, use:

```bash
python3 experiments/cmf/run.py simulate --backend e2 \
  --config results/<data-hora>/selected-config.json --name perfil-calibrado-e2
```

## Chegadas independentes e refinamento de medições

A auditoria dos CSVs dos autores identificou bloqueios do mesmo usuário
separados por intervalos menores que a duração média de uma conexão. A opção
`arrival_clock=independent` programa pedidos independentes da duração da chamada:
pedidos durante uma conexão ativa são registrados como `traffic_busy` e ignorados;
pedidos de um usuário desconectado tentam admissão. Uma recusa não impõe uma
espera fictícia de 60 s. `arrival_distribution=normal` é uma hipótese apoiada
pela média/desvio informados no suplemento, apesar do texto também mencionar
Poisson. Esses comportamentos não estão confirmados como o código dos autores.

`traffic.csv` conserva todos os instantes e durações oferecidos, inclusive pedidos
ignorados enquanto o usuário estava ocupado. A validação compara esse fluxo
exógeno entre políticas; as tentativas efetivas podem diferir conforme o estado
de conexão. Um identificador de geração impede que o término de um pedido
antigo encerre uma conexão mais recente. `arrival_clock=idle` mantém o modelo
anterior para compatibilidade.

```bash
# Segunda etapa: chegadas independentes e normais
python3 experiments/cmf/refit.py

# Refinamento a partir do perfil escolhido nessa etapa
python3 experiments/cmf/polish.py --config results/<etapa-2>/selected-config.json

# Execução supervisionada, com job.json e job.log em results/<data-hora>/
python3 experiments/cmf/job.py refit
python3 experiments/cmf/job.py polish --config results/<etapa-2>/selected-config.json
```

O refinamento testa ainda:

- `slow_fading_margin_in_signal` e `interference_margin_in_signal`: controlam
  separadamente se cada reserva de planejamento atenua todas as amostras.
- `control_emit_changes_only=true`: os controladores só enviam parâmetros
  diferentes dos já aplicados. Uma rejeição continua sendo tentada nos ciclos
  posteriores; uma escrita inalterada não renova a reserva do CMF. A opção é
  implementada tanto no controlador interno como nos xApps E2.
- `measurement_noise_std_db`: incerteza sintética correlacionada, em dB, nas
  medições usadas para associação e A3. A correlação temporal é controlada por
  `measurement_noise_correlation_s`. O sinal físico usado para cobertura,
  SINR, RLF e taxa permanece sem essa perturbação. Trata-se de uma hipótese
  calibrada de medição; o artigo não fornece esses parâmetros.

Todos os padrões mantêm o comportamento anterior: sem perturbação e com
escritas periódicas. Os estágios preservam plano, dados reais, configurações,
fontes e critérios de seleção. O resultado continua sendo um modelo calibrado,
não uma identificação do simulador original.

## Organização

```text
experiments/cmf/
├── config.json             Cenário e hipóteses configuráveis
├── figure6.json            Valores publicados, somente para comparação
├── include/cmf.hpp         Tabelas MRO/MLB e lógica CD/CR
├── ns3/orange-cmf.cc        Simulação de sistema ns-3 com propagação UMa
├── ns3/CMakeLists.txt       Alvo isolado orange-cmf
├── e2/                     Codec RC, xApps, CMF no RIC e patches locais
├── e2_runner.py            Supervisão e auditoria dos processos E2
├── run.py                  Compilação, execução e proveniência
├── outputs.py              Pastas de execução por data/hora de Belém
├── analysis.py             Indicadores, comparações e gráficos
└── tests/                  Testes C++ e Python
```

O executor copia as fontes para `scratch/orange-cmf/` na instalação ns-3 e
compila o alvo `orange-cmf`. Edite as fontes em `experiments/cmf/`; a cópia em
`scratch/` é gerada novamente.

## Cenário e controles

- 19 células sem setores em grade hexagonal, separadas por 600 m.
- 380 usuários: 80% a 5 m/s, 20% a 25 m/s. Atualização a cada 0,05 s,
  probabilidade de mudança de direção 0,0006 por atualização e mudança na borda.
- Perfis: 96 kb/s (60%), 5 Mb/s (30%) e 24 Mb/s (10%).
- 2,1 GHz, 20 MHz, 100 PRBs, 12 subportadoras/PRB, espaçamento de 15 kHz,
  potência de 28 dBm, alturas de 10 m/1,6 m e margens do suplemento.
- MRO: janela de 240 s para razões ping-pong/handovers e RLF/handovers,
  mapeadas nas tabelas publicadas de TTT e histerese.
- MLB: carga da célula mapeada na tabela publicada de CIO.
- DCD: mesma célula e parâmetro, com xApps distintos.
- ICD: mesma célula e grupo `AffectHandover` (TTT, histerese, CIO, potência,
  inclinação elétrica), com xApps distintos.
- Resolução: `disabled`, `prioritize_mro`, `prioritize_mlb`.
- Cada comando tem uma validade. Somente comandos aceitos entram no conjunto
  de decisões ativas; todas as tentativas ficam no log de auditoria.
- ImCD não é implementado; também não foi avaliado no experimento do artigo.

Os xApps emitem valores desejados a cada período de controle. A ordem é
MRO-TTT, MRO-histerese, MLB-CIO, constante nos três modos. Comandos da aplicação
prioritária são aceitos mesmo em conflito. Comandos anteriores já aplicados
não são desfeitos retroativamente.

## Hipóteses e limites da reprodução

O original não especifica completamente:

- Semente, repetições e implementação do simulador.
- Chegadas: Poisson com média 20 s implica desvio 20 s, mas o suplemento
  também informa desvio 3 s. `poisson` usa intervalos exponenciais; `normal`
  usa normal positiva com média 20 s/desvio 3 s. Durações são normais positivas,
  com média 60 s/desvio 15 s.
- Condição LoS/NLoS e atualização do canal. O padrão é UMa probabilístico do
  ns-3; LoS é uma análise de sensibilidade, não uma configuração confirmada dos autores.
- Polígono exato: usamos o fecho convexo das células hexagonais.
- Cadência de controle e validade: adotamos 1 s/1,1 s.
- Admissão, scheduler, RLF e satisfação: a capacidade usa Shannon com gap/limite
  configuráveis e duas camadas espaciais. A alocação é proporcional à demanda
  em PRBs. Não há pacotes, HARQ, filas MAC/RLC ou MIMO completo.
- CIO: positivo penaliza o escore da célula carregada neste modelo. A convenção
  deve ser revista antes de portar o controle para um Service Model real.

A altura de BS de 10 m do suplemento fica fora da altura nominal de 25 m do
UMa 38.901; mantemos 10 m e registramos a extrapolação. A sensibilidade de
-80 dBm é aplicada à potência recebida calculada. O original não esclarece
onde aplica esse limiar. Timers de handover/RLF são quantizados a 0,05 s.

A primeira execução completa com UMa probabilístico teve poucas conexões e
nenhum handover: **não reproduziu a Figura 6**. Essa divergência é preservada;
outras hipóteses são experimentos separados, sem ajustar artificialmente KPIs.

## Resultados

```text
results/
└── AAAA-MM-DD_HH-MM-SS/
    ├── experiment.json
    ├── config.json
    ├── summary.json
    ├── report.md
    ├── comparison.csv
    ├── figure6-comparison.png
    ├── figure6-comparison.svg
    ├── configure.log
    ├── build.log
    ├── disabled/
    ├── prioritize_mro/
    └── prioritize_mlb/
```

As execuções antigas foram migradas com hashes dos arquivos conferidos.
Suas datas foram estimadas pelo primeiro arquivo de saída preservado; isso
está identificado em `experiment.json`. O histórico da migração também fica
em uma pasta datada dentro de `results/`.

Cada modo produz `kpis.csv`, `events.csv`, `commands.csv`, `cells.csv`,
`topology.csv`, `boundary.csv`, `users.csv`, `diagnostics.csv`, `radio-events.csv`,
`metadata.json` e log de execução.
O diretório principal contém `summary.json`, `comparison.csv`, `report.md`,
`assessment.json`, `validation.json`, proveniência e gráficos PNG/SVG.

Eventos são contados em `[150,1000]` s no cenário completo. Médias usam somente
amostras finitas após o aquecimento. Dados ausentes não viram zero. Os três
modos usam as mesmas chamadas oferecidas, usuários e topologia.

`user_satisfaction` considera chamadas admitidas. Confira também
`offered_user_satisfaction`, que inclui as oferecidas bloqueadas/perdidas como
zero; satisfação alta dos poucos admitidos não significa cobertura adequada.
Cada bloqueio/RLF é um evento de conexão, sem repetir a falha a cada atualização.

### Reanálise do suplemento

| Indicador | Sem CMF | Prioridade MRO | Prioridade MLB |
|---|---:|---:|---:|
| Handovers | 15701 | 14492 | 15809 |
| Ping-pong | 12839 | 11869 | 12875 |
| RLF | 287 | 284 | 308 |
| Bloqueios | 2832 | 2905 | 2617 |

A Figura 6 informa 14493 handovers e 11870 ping-pongs no modo MRO, uma
ocorrência a mais em cada contador. Não substituímos os contadores brutos.
As médias de carga e satisfação coincidem com a precisão de uma casa decimal.

## Testes

```bash
g++ -std=c++17 -Wall -Wextra -Werror experiments/cmf/tests/test_cmf.cc -o /tmp/orange-test-cmf
/tmp/orange-test-cmf
python3 -m pytest -q experiments/cmf/tests
```

Cobrem fronteiras das tabelas, DCD/ICD, prioridades, alvos, expiração, aquecimento,
NaNs e contagem. O runner verifica igualdade da carga oferecida, balanço de
admissões/bloqueios, limites dos KPIs e sequências A-B-A dos ping-pongs.

## Lote de 500 rodadas com FlexRIC/E2

```bash
python3 experiments/cmf/batch.py start --rounds 500 --start-seed 10000
```

Uma rodada contém os três modos: sem CMF, prioridade MRO e prioridade MLB.
O comando acima executa 1.500 simulações de 1.000 s, com aquecimento de 150 s,
19 células e 380 usuários. O perfil calibrado permanece fixo. As sementes
começam em 10000, com passo 5000003, e são compartilhadas entre os modos.
Esse espaçamento evita reutilização exata das chaves dos fluxos de usuários
entre as 500 rodadas.
Nenhuma semente é selecionada ou descartada conforme o resultado.

O processo é supervisionado em segundo plano. A pasta `results/<data-hora>/`
contém `plan.json`, fontes, executáveis e bibliotecas congelados, `batch.log`,
`progress.json`, `summary.json`, `round-metrics.csv` e `report.md`.
`round-0001/` até `round-0500/` reúnem configurações e dados de cada rodada.
Cada modo conserva seu diretório `attempt-01/`; tentativas falhas são
preservadas e identificadas. Até duas tentativas automáticas são feitas por
modo em cada lançamento. Uma falha persistente interrompe o lote, permitindo
retomada posterior com a mesma semente e parâmetros.

```bash
# Consultar andamento
python3 experiments/cmf/batch.py status --batch results/<data-hora>

# Retomar após uma interrupção; modos concluídos são verificados e reutilizados
python3 experiments/cmf/batch.py resume --batch results/<data-hora>
```

As médias, desvios entre rodadas, medianas e diferenças pareadas usam apenas
rodadas com os três modos concluídos e validados. O progresso também informa
quantas simulações individuais terminaram. Essas estimativas são parciais até
`status=complete`; amostras temporais não são tratadas como rodadas independentes.
Não há novo ajuste de parâmetros durante o lote.

Os CSVs permanecem disponíveis sem compactação. Logs e bancos auxiliares dos
xApps são compactados sem perda como `.gz` após a validação. Cada checkpoint
registra os hashes dos dados e dos arquivos compactados. Os bancos dos xApps
ficam na própria pasta do modo, em vez de acumular em `/tmp`.

O executor verifica os artefatos congelados e as dependências, mantém reserva
mínima de 5 GiB no disco e não sobrescreve resultados concluídos. Recompilar
o projeto durante o lote não substitui os executáveis e DSOs já congelados.
O lote deve permanecer na mesma máquina/pasta para retomada; mudanças em
bibliotecas do sistema são detectadas. O tempo esperado é da ordem de 21 h,
a ser atualizado com as durações observadas. A máquina precisa permanecer
ligada e sem suspensão para manter a execução contínua.

## Painel de acompanhamento em tempo real

Na raiz do projeto:

```bash
# Detecta automaticamente o lote ativo; atualiza a cada 2 segundos
python3 experiments/cmf/monitor.py

# Escolher o lote explicitamente
python3 experiments/cmf/monitor.py --batch results/2026-11-27_02-20-04

# Imprimir uma única leitura, sem interface interativa
python3 experiments/cmf/monitor.py --once
```

O painel mostra rodada, modo, semente, tentativas, simulações validadas,
previsão de término, tempo simulado e velocidade de execução. Também apresenta
contagens parciais de HO, ping-pong, RLF e bloqueios após o aquecimento, a última
amostra de carga/satisfação gravada e as médias entre rodadas completas.
Em terminais maiores, exibe ainda os resultados da última rodada completa;
`--details` força essa tabela. Terminais pequenos usam uma apresentação compacta.

O monitor apenas lê os arquivos; não modifica o lote nem seus checkpoints.
`Ctrl+C` fecha somente o monitor. Ele permanece aberto após a conclusão ou
falha para permitir a leitura do estado final. Os CSVs em gravação podem
atrasar por buffer: o painel identifica o tempo observado no log e o tempo
da última amostra KPI disponível. Linhas incompletas são guardadas até sua
conclusão, sem contar eventos novamente. Dados atuais são parciais; as médias
acumuladas usam somente rodadas completas, validadas e pareadas.
