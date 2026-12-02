# Instalação nesta máquina

Ambiente: Ubuntu 24.04, raiz `/home/thiagorm/Projects/Orange-Nuclear`.
As bibliotecas estão instaladas em `.local/` dentro do projeto.

## Estado atual

FlexRIC, seus nove Service Models, os xApps C e E2SIM foram compilados.
O compilador ASN.1 e nlohmann/json foram instalados em `.local/`.
O ns-3 foi compilado com NR, mmWave, oran-interface, LTE e energy.
Foi necessário instalar também `libcurl4-openssl-dev`, exigido pelo
módulo NR e ausente no guia original.

Validação fim a fim concluída em 24/11/2026 com o cenário
`scenario-zero-with_parallel_loging`, `simTime=1`, uma estação mmWave e um UE.
O RIC recebeu os pedidos de dois nós E2, aceitou KPM/RC e o ns-3 recebeu duas
mensagens `SETUP-RESPONSE-SUCCESS`. A simulação terminou com código 0 e o RIC
encerrou com sucesso. Logs em `logs/ric-ns3.log` e `logs/ns3-e2.log`.
Os processos da validação foram encerrados após o teste.

Teste do FlexRIC com `emu_agent_gnb` concluído: o RIC recebeu
`E2 SETUP-REQUEST`, aceitou os nove Service Models e o agente recebeu
`E2 SETUP RESPONSE`. Ambos encerraram com sucesso. Logs em
`logs/ric-smoke.log` e `logs/agent-smoke.log`.

O endereço `wines-lab/ns-O-RAN-flexric` do guia original retorna erro.
Foi usada a origem oficial `https://github.com/Orange-OpenSource/ns-O-RAN-flexric`.
O submódulo E2SIM contém um gitlink sem URL para `nlohmann_json_release`;
os módulos principais foram inicializados individualmente.

Versões baixadas:

- ns-O-RAN-flexric: `1398bb8d70791b8ee342da5101bc66fad01a6a86`
- FlexRIC: `f56d4487507c7ace392f1ec3f598e7eeda670acc` (recomendado pela Orange)
- E2SIM: `732d64703bb7f4ba585c434a133cf4cf23972298`
- mmwave-LENA-oran: `3b4c4f10d46129ba2e8ca382374459ba27051fdb`
- oran-interface: `95fba5add42ac1c05e2bbde1d3d88329ba35bdc9`
- NR: `35eeab6de3548bd838d95502af0382bd7bc64c39`
- ASN.1 (`https://github.com/mouse07410/asn1c`): `a20d29aeb6a794e0754397eb7af2e95c346c63db`
- nlohmann/json: `v3.11.3` (`9cca280a4d0ccf0c08f47a99aa71d1b0e52f8d03`)

A revisão atual de ASN.1 apresentou erro de dependência circular no RRC;
a revisão de 2024 acima compilou os tipos usados pelo FlexRIC.
O script gera primeiro o alvo `asn1_nr_rrc` para disponibilizar os cabeçalhos
antes da compilação dos objetos do banco de dados dos xApps.

## Dependências e compilação

As dependências já estão instaladas nesta máquina. Para referência:

```bash
sudo apt-get update
sudo apt-get install -y bison flex libsctp-dev lksctp-tools swig libpcre2-dev libeigen3-dev libcurl4-openssl-dev
```

Depois, na raiz do projeto:

```bash
bash scripts/build.sh
```

O script usa quatro tarefas de compilação por padrão (`JOBS=4`), E2AP v1 e
KPM v3. Os exemplos C/xApps são compilados; bindings Python estão desativados.
O script usa o compilador ASN.1 local para gerar os tipos RRC dos xApps.
O log da retomada fica em `logs/build.log`.

## Ativação e execução após compilar

```bash
source ./env.sh
bash scripts/run-ric.sh
```

Em outro terminal, na raiz do projeto:

```bash
bash scripts/run-scenario.sh --simTime=1 --N_MmWaveEnbNodes=1 --N_Ues=1
```

Confira nos logs do RIC a troca E2 Setup Request/Response.
Sem parâmetros, o cenário usa os valores originais, incluindo 1000 segundos
de tempo simulado; o comando acima executa uma simulação curta.
`env.sh` configura os caminhos somente no terminal atual; não altera `~/.bashrc`.
