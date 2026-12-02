# Validação executada nesta máquina

## Estado

O modelo de sistema MRO/MLB/CMF está implementado no ns-3 do Orange-Nuclear.
Há um backend interno e um novo backend E2 com dois xApps externos, métricas
KPM, controles RC e CMF no caminho de comandos do FlexRIC. A implementação do
transporte passou na execução completa dos três modos após a correção do
recebimento de eventos do iApp no RIC.

A reanálise recupera os resultados dos autores, com uma ocorrência de diferença
nos contadores MRO descrita no README. **A simulação nova ainda não reproduz
numericamente o artigo.** O suplemento público não inclui o simulador original,
semente ou todos os detalhes necessários à equivalência.

## Verificações

- Compilação do alvo `orange-cmf` na instalação ns-3 existente.
- Testes C++ de tabelas, DCD/ICD, prioridade e expiração de comandos.
- Oito testes Python de aquecimento, dados ausentes, contadores, referência,
  sequências A-B-A e igualdade da carga oferecida entre políticas.
- Teste curto dos três modos: 12 s, 20 usuários, aquecimento de 2 s.
- Execução completa dos três modos: 1000 s, 380 usuários, 19 células,
  aquecimento de 150 s, UMa probabilístico.
- Sensibilidade completa dos três modos com UMa LoS.
- Duas execuções de 60 s/40 usuários com a mesma semente: arquivos de eventos,
  KPIs, comandos, células, usuários e topologia idênticos byte a byte.
- Mesmas 4909 tentativas de chamada oferecidas nos três modos completos.

## Dados dos autores recalculados

| Indicador | Sem CMF | Prioridade MRO | Prioridade MLB |
|---|---:|---:|---:|
| Satisfação | 92,3476% | 92,5030% | 92,9561% |
| Carga média | 82,1045% | 82,9571% | 82,1717% |
| Handovers | 15701 | 14492 | 15809 |
| Ping-pong | 12839 | 11869 | 12875 |
| RLF | 287 | 284 | 308 |
| Bloqueios | 2832 | 2905 | 2617 |

Arquivos: `results/2026-11-25_03-46-12/`. Esses valores vêm dos CSVs dos autores.

## Nova simulação: UMa probabilístico

| Indicador | Sem CMF | Prioridade MRO | Prioridade MLB |
|---|---:|---:|---:|
| Carga média | 2,3333% | 2,3333% | 2,3333% |
| Satisfação incluindo chamadas oferecidas | 4,5455% | 4,5455% | 4,5455% |
| Handovers | 0 | 0 | 0 |
| RLF | 346 | 346 | 346 |
| Bloqueios | 3664 | 3664 | 3664 |

O limiar de -80 dBm aplicado ao sinal UMa probabilístico limita as conexões.
Esse resultado não permite avaliar o ganho de mitigação de handover. Seus dados
foram preservados em `results/2026-11-25_03-33-34/`.

## Sensibilidade: UMa LoS

| Indicador | Sem CMF | Prioridade MRO | Prioridade MLB |
|---|---:|---:|---:|
| Carga média | 45,2326% | 44,3357% | 49,6053% |
| Satisfação entre chamadas admitidas | 98,5570% | 98,6105% | 98,7488% |
| Satisfação incluindo chamadas oferecidas | 63,3400% | 62,8932% | 74,0281% |
| Handovers | 602 | 555 | 2103 |
| Ping-pong | 15 | 1 | 120 |
| RLF | 1610 | 1617 | 876 |
| Bloqueios | 558 | 562 | 537 |

MRO reduziu handovers em aproximadamente 7,8% nessa execução; os demais KPIs e
a escala dos eventos diferem do artigo. Isso não demonstra equivalência.
LoS é uma hipótese exploratória, sem confirmação de uso pelos autores.
Arquivos: `results/2026-11-25_03-38-38/`.

## Pendências para reprodução exata

É necessário esclarecer canal, capacidade, admissão, processos de chamadas,
RLF, satisfação, cadência de controle, validade dos comandos e semente originais.
As escolhas desta implementação constam no README e nos metadados de execução.

## Correção da confirmação E2

O iApp do FlexRIC registrava seu socket com `EPOLLET`, mas o laço de eventos
consumia apenas um registro SCTP por notificação. Mensagens simultâneas dos
dois xApps podiam permanecer na fila sem nova borda, levando a timeout.
A correção usa `EPOLLIN` por nível: o socket continua sinalizado enquanto
houver registros para consumir. Não houve aumento dos limites de espera nem
reenvio que pudesse aplicar o mesmo comando duas vezes.

O patch persistente está em `e2/install.py` e é aplicado à instalação local
pelo executor. O novo teste `e2/test_iapp_events.c` usa as funções reais de
`asio_iapp.c`, enfileira dois datagramas antes do primeiro evento e verifica
o consumo em duas iterações. O teste falhou com a configuração original
`EPOLLET` e passou com a correção. Os arquivos dos testes anteriores com
falhas foram preservados.

### Execuções aprovadas

- `results/2026-11-25_05-39-32/`: 60 s, 20 usuários, três modos;
  10.431 comandos auditados.
- `results/2026-11-25_05-40-21/`: 1.000 s, 380 usuários, 19 células,
  aquecimento de 150 s, três modos; 171.171 comandos auditados.
- `results/2026-11-25_05-43-02/`: repetição completa com as fontes finais;
  outros 171.171 comandos auditados, sem falhas de confirmação. Os hashes
  das fontes coincidem com os arquivos validados.

Em cada modo, `transport-validation.json` compara todos os comandos enviados
pelos xApps com as decisões do RIC e os comandos efetivamente aplicados.
Todos os enviados foram auditados e somente os aceitos foram aplicados.
`processes.json` registra encerramento zero do RIC, agente E2, MRO e MLB.

A suíte local passou: 14 testes Python, testes C++ do CMF, regressão do laço
de eventos e testes de codec RC, isolamento de perfil, metadados inválidos,
identidade de xApp e respostas antecipadas, incorretas, negativas e ausentes.
O timeout no teste unitário de resposta ausente é intencional.

A execução de 05-40-21 foi iniciada com instrumentação opcional de depuração
que foi retirada durante a execução; seus hashes registram essa versão de
partida. A repetição de 05-43-02 valida as fontes finais sem essa instrumentação.

### Limite da validação

Essa correção valida o transporte de controles nesta bancada. Ainda falta
obter equivalência do modelo de rádio, tráfego, RLF e satisfação com o
simulador dos autores. O artigo e seu suplemento não fornecem todos esses
detalhes. A comunicação funcional não implica reprodução numérica do artigo.

## Calibração exploratória com diagnósticos

Estudo em `results/2026-11-25_13-30-57/`: 21 execuções completas, sete
hipóteses e três sementes (2023, 2024, 2025), sempre sem CMF e com backend
interno. Plano registrado antes das execuções. São 19 células, 380 usuários,
1.000 s e aquecimento de 150 s em cada caso.

Os arquivos `events.csv`, `kpis.csv`, `users.csv` e `topology.csv` do LoS com
semente 2023 permaneceram idênticos byte a byte aos da execução E2 anterior
`results/2026-11-25_05-48-37/disabled/`. Os diagnósticos não alteraram as
métricas ou as decisões. Causas de bloqueios e RLF foram conferidas contra
os eventos em todos os 21 casos. Os hashes das fontes coincidem com a
proveniência registrada. Nenhuma hipótese reproduziu todos os indicadores.

Evidência principal: 4.922 dos 4.925 RLF do LoS original, somando as três
sementes, envolveram sinal abaixo da sensibilidade na célula servidora.
`diagnosis.md` explica os efeitos de cada hipótese e as limitações.
`sensitivity.png` e `sensitivity.svg` mostram todas as sementes e médias.

O teste E2 de integração dos novos diagnósticos está em
`results/2026-11-25_13-40-37/`: três modos de 3 s, todos os controles auditados
e todos os processos encerrando com código zero. A suíte local passou com
16 testes Python, além dos testes C++/C já existentes.

## Perfil calibrado — aproximação conjunta dos resultados

Perfil executável: `experiments/cmf/config-calibrated.json`. A configuração
original foi preservada. O ajuste usa todos os seis indicadores nos três
modos; é calibração supervisionada aos agregados da Figura 6.

- `results/2026-11-26_00-11-00/`: primeira busca, interrompida pela sessão
  de execução; casos completos e fontes foram preservados.
- `results/2026-11-26_00-21-30_02/`: 26 casos completos com chegadas
  independentes; escolha na semente 2023 e avaliação nas sementes 2026/2027.
- `results/2026-11-26_00-32-02/`: 28 casos completos com margens separadas,
  incerteza de medição e envio apenas de mudanças; avaliação posterior nas
  sementes 2028/2029. Seleção baseada somente no treinamento.
- `results/2026-11-26_17-16-47/`: execução E2 completa, 19 células,
  380 usuários, 1.000 s, aquecimento de 150 s e três modos.

A execução E2 auditou 32.015 comandos: 30.313 aceitos/aplicados e 1.702
rejeitados. Todos os processos terminaram com código zero. A validação
confirmou a igualdade entre comandos aceitos e aplicados, a ausência de
escritas aceitas redundantes e as sequências de conexão. As cargas exógenas
foram idênticas entre políticas, conforme `traffic.csv` e `validation.json`.
A suíte final passou: 26 testes Python, testes C++ de CMF e testes C de
codec/controle e recepção de eventos.

Sem CMF, os resultados E2 foram 13.198 HO, 7.019 ping-pongs, 282 RLF,
3.580 bloqueios, 81,405% de carga e 86,202% de satisfação entre admitidas.
`calibration-comparison.md` e os gráficos PNG/SVG mostram os três modos,
os valores publicados e a execução original. O erro logarítmico conjunto
caiu de 9,057386 para 0,072766; essa medida é específica da função de ajuste,
e não uma porcentagem de equivalência científica.

Ainda há diferenças em ping-pong, bloqueios, satisfação e magnitude dos
benefícios entre políticas. A satisfação entre admitidas permanece sem
equivalência comprovada com a definição dos autores. A geometria e os tempos
nos CSVs/figuras originais também apresentam ambiguidades em relação ao texto;
a auditoria está em `results/2026-11-26_00-11-00/reference-audit.json`.

As fontes exatas do teste E2 estão em `sources/` dentro da pasta do experimento,
com os hashes originais. Após a validação, a descrição textual do modelo foi
corrigida para mencionar rank efetivo configurável em vez de duas camadas
fixas; a fórmula já usava o valor configurado, e nenhum cálculo foi alterado.

## Lote de 500 rodadas solicitado

Lote principal: `results/2026-11-27_02-20-04/`. Planeja 500 rodadas completas,
1.500 simulações E2, sementes distintas e modelo calibrado fixo. O estado real
e o número concluído ficam em `progress.json`; este registro não afirma que
as 500 rodadas já terminaram. As estimativas usam somente rodadas completas.

Antes do início, uma rodada piloto de 60 s/20 usuários passou nos três modos,
inclusive congelamento do runtime, compactação dos logs/bancos e retomada sem
repetir modos concluídos. Registro: `results/2026-11-26_18-02-29_02/`.

O primeiro lote parou após 20 rodadas completas, no encerramento de um xApp
na rodada 21. Esses resultados permanecem em `results/2026-11-26_20-25-46/`,
separados do lote principal. A semente 10020 passou após incluir um eventfd
para despertar imediatamente a recepção ao parar o xApp. A verificação está
em `results/2026-11-27_02-18-10/`. A alteração é de desligamento e não modifica
os cálculos do cenário. A causa completa da falha intermitente não foi
reproduzida sob depurador; o sinal explícito elimina a dependência da espera
passiva do epoll durante a parada.

As sementes consecutivas foram substituídas por passo 5000003. O teste verifica
que as 500 rodadas e 380 usuários não reutilizam chaves em nenhuma das três
famílias de fluxos std::mt19937_64 do cenário. Os 31 testes Python passaram,
assim como os testes C/C++ existentes e a nova regressão de despertar com
notificação anterior e posterior à entrada no epoll.
