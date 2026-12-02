#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/../env.sh"
cd "$ORANGE_ROOT/ns-O-RAN-flexric/mmwave-LENA-oran"
exec ./ns3 run "scratch/scenario-zero-with_parallel_loging $*"
