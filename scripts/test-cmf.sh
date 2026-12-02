#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
mkdir -p .cache/cmf
g++ -std=c++17 -Wall -Wextra -Werror experiments/cmf/tests/test_cmf.cc -o .cache/cmf/test-cmf
.cache/cmf/test-cmf
if [[ -f flexric/build/CMakeCache.txt ]] && grep -q '^ORANGE_CMF_SOURCE_DIR:' flexric/build/CMakeCache.txt; then
  cc -std=gnu11 -Wall -Wextra -Werror -Iflexric/src/ric/iApp \
    experiments/cmf/e2/test_iapp_events.c flexric/src/ric/iApp/asio_iapp.c \
    -o .cache/cmf/test-iapp-events
  .cache/cmf/test-iapp-events
  cc -std=gnu11 -Wall -Wextra -Werror -pthread -Iflexric/src/xApp -Iexperiments/cmf/e2 \
    experiments/cmf/e2/test_shutdown_wake.c experiments/cmf/e2/shutdown_wake.c \
    flexric/src/xApp/asio_xapp.c -o .cache/cmf/test-shutdown-wake
  .cache/cmf/test-shutdown-wake
  cmake --build flexric/build --target cmf_codec_test -j4
  flexric/build/cmf_codec_test .cache/cmf/codec-audit.csv
fi
python3 -m pytest -q experiments/cmf/tests
