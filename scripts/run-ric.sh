#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/../env.sh"
exec "$ORANGE_ROOT/flexric/build/examples/ric/nearRT-RIC" \
  -c "$ORANGE_PREFIX/etc/flexric/flexric.conf" \
  -p "$ORANGE_PREFIX/lib/flexric/" "$@"
