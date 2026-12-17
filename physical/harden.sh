#!/bin/bash
# Local hardening of T1 with the same settings Tiny Tapeout uses (ttsky template + tt-support-tools).
# Needs Docker and the hpretl/iic-osic-tools image (LibreLane, OpenROAD, Magic, Netgen, PDK sky130A).
# config_local.json is src/config.json plus the fields that tt-support-tools adds on the Tiny Tapeout servers.
# Usage: bash harden.sh [build folder, /tmp/t1_harden by default]. Results and explanations are in PHYSICAL.md
# Локальная разводка T1 теми же настройками, что даёт Tiny Tapeout (шаблон ttsky + tt-support-tools).
# Нужен Docker и образ hpretl/iic-osic-tools (LibreLane, OpenROAD, Magic, Netgen, PDK sky130A).
# config_local.json это src/config.json плюс поля, которые на серверах Tiny Tapeout добавляет tt-support-tools.
# Запуск: bash harden.sh [папка сборки, по умолчанию /tmp/t1_harden]. Итоги и пояснения в PHYSICAL.md
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"; B="${1:-/tmp/t1_harden}"
# A build always owns a fresh directory. Never remove or chmod an existing tree.
mkdir -p -- "$(dirname -- "$B")"
mkdir -- "$B" || { echo "Choose a new build directory: $B" >&2; exit 1; }
B="$(cd -- "$B" && pwd -P)"
mkdir "$B/src" "$B/def"
cp "$HERE"/../src/*.v "$B/src/"; cp "$HERE"/def/*.def "$B/def/"; cp "$HERE"/config_local.json "$B/config.json"
chmod -R a+rwX "$B"
docker run --rm -e PDK=sky130A -e STD_CELL_LIBRARY=sky130_fd_sc_hd -v "$B":/work -w /work --entrypoint /bin/bash hpretl/iic-osic-tools:latest -lc \
  "librelane --pdk sky130A --pdk-root /foss/pdks --manual-pdk --scl sky130_fd_sc_hd --run-tag run config.json"
