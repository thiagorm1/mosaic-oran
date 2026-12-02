#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/../env.sh"

missing=()
for package in build-essential cmake ninja-build libsctp-dev libsqlite3-dev libcurl4-openssl-dev libeigen3-dev bison flex autoconf automake libtool; do
  if ! dpkg-query -W -f='${Status}' "$package" 2>/dev/null | grep -qx 'install ok installed'; then
    missing+=("$package")
  fi
done
if ((${#missing[@]})); then
  printf 'Dependências ausentes: %s\n' "${missing[*]}" >&2
  printf 'Instale com: sudo apt-get install -y %s\n' "${missing[*]}" >&2
  exit 1
fi

if [[ ! -f "$ORANGE_PREFIX/include/nlohmann/json.hpp" ]]; then
  cmake -S "$ORANGE_ROOT/build-support/json" -B "$ORANGE_ROOT/build-support/json/build" \
    -DJSON_BuildTests=OFF -DCMAKE_INSTALL_PREFIX="$ORANGE_PREFIX"
  cmake --install "$ORANGE_ROOT/build-support/json/build"
fi

jobs="${JOBS:-4}"
mkdir -p "$ORANGE_ROOT/logs" "$ORANGE_PREFIX"
exec > >(tee "$ORANGE_ROOT/logs/build.log") 2>&1

if [[ ! -x "$ORANGE_PREFIX/bin/asn1c" ]]; then
  (
    cd "$ORANGE_ROOT/build-support/asn1c"
    autoreconf -iv
    ./configure --prefix="$ORANGE_PREFIX"
    make -j "$jobs"
    make install
  )
fi

# Os fontes já foram baixados nos commits recomendados pelo projeto Orange.
cmake -S "$ORANGE_ROOT/flexric" -B "$ORANGE_ROOT/flexric/build" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$ORANGE_PREFIX" \
  -DCMAKE_INSTALL_LIBDIR=lib -DE2AP_VERSION=E2AP_V1 -DKPM_VERSION=KPM_V3_00 \
  -DXAPP_MULTILANGUAGE=OFF -DUNIT_TEST=OFF \
  -DASN1C_EXEC="$ORANGE_PREFIX/bin/asn1c" -DASN1C_EXEC_PATH="$ORANGE_PREFIX/bin/asn1c"
# Gere os cabeçalhos antes que os objetos do banco dos xApps sejam compilados.
cmake --build "$ORANGE_ROOT/flexric/build" --target asn1_nr_rrc -j "$jobs"
cmake --build "$ORANGE_ROOT/flexric/build" -j "$jobs"
cmake --install "$ORANGE_ROOT/flexric/build"

e2sim="$ORANGE_ROOT/ns-O-RAN-flexric/e2sim-kpmv3/e2sim"
cmake -S "$e2sim" -B "$e2sim/build" -DDEV_PKG=1 -DLOG_LEVEL=2 \
  -DCMAKE_INSTALL_PREFIX="$ORANGE_PREFIX" -DCMAKE_INSTALL_LIBDIR=lib
cmake --build "$e2sim/build" -j "$jobs"
cmake --install "$e2sim/build"

cd "$ORANGE_ROOT/ns-O-RAN-flexric/mmwave-LENA-oran"
./ns3 configure --build-profile=optimized --disable-tests --disable-examples \
  --enable-modules=nr,mmwave,oran-interface,lte,energy -- \
  "-DCMAKE_SHARED_LINKER_FLAGS=-L$ORANGE_PREFIX/lib" \
  "-DCMAKE_EXE_LINKER_FLAGS=-L$ORANGE_PREFIX/lib"
./ns3 build -j "$jobs"
