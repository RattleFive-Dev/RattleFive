#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# build.sh FOLDER: builds the Rattle compiler from a pinned commit of anthropics/rattle.
#
# The stages are those of Rattle's own rattle/bootstrap.sh (Copyright 2026 Anthropic PBC, Apache-2.0),
# run with its own bootstrap/steps.sh. The change is that a finished stage leaves a mark, and an
# unfinished stage 1 is kept, so a later run in the same folder carries on.
set -euo pipefail
COMMIT=3237c1496bb7566637d2bacf51c67d8c984d4e56
KNOWN=f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0   # reported by other builds of COMMIT

src=$1
if [ ! -d "$src/.git" ]; then
  git init -q "$src"
  git -C "$src" remote add origin https://github.com/anthropics/rattle
  git -C "$src" fetch -q --depth 1 origin "$COMMIT"
  git -C "$src" checkout -q --detach FETCH_HEAD
fi
[ "$(git -C "$src" rev-parse HEAD)" = "$COMMIT" ]
[ -z "$(git -C "$src" status --porcelain --untracked-files=no)" ]

(cd "$src/antt" && { rustup show active-toolchain || rustup toolchain install; } && rustup target add x86_64-unknown-linux-musl)

# Most of stage 1's processes fit in 3 GiB. One that doesn't is run again with fewer jobs and more memory.
export JOBS=${JOBS:-4} JOB_MEMORY=${JOB_MEMORY:-3}

cd "$src/rattle"
source bootstrap/steps.sh
mkdir -p build/stage1 build/done
export ANTT_CACHE_DIR=$PWD/build/stage1/antt-cache

now() { echo "[$(date -u +%H:%M:%S)] $*"; }

# stage NUMBER FUNCTION: runs a stage unless an earlier run finished it.
stage() {
  if [ -e "build/done/$1" ]; then now "Stage $1 is already done"; return; fi
  now "Stage $1"
  [ "$1" -le 1 ] || rm -rf "build/stage$1"
  mkdir -p "build/stage$1"
  "$2" "$1"
  touch "build/done/$1"
}

prepare() { generate_sources; bootstrap/mounts/generate.sh; }

first() {
  { while sleep 600; do now "  stage 1: $(find build/stage1/bootstrap.work -maxdepth 1 -type f ! -name '*.*' 2> /dev/null | wc -l) steps finished"; done; } &
  local ticker=$!
  compile_with_antt build/stage1/bootstrap
  kill "$ticker" 2> /dev/null || true
}

second() {
  compile_with_prover build/stage1/bootstrap build/stage2
  build_image
  link build/stage1/bootstrap build/stage2 rattle --image $image
}

third() {
  optimize build/stage2/rattle build/stage3
  link build/stage2/rattle build/stage3 rattle --image $image
}

optimized() {
  optimize "build/stage$(($1 - 1))/rattle" "build/stage$1" -O3 --profile compiler/cli/rattle/profile.txt
  link "build/stage$(($1 - 1))/rattle" "build/stage$1" rattle --image $image
}

now "AnTT"
build_antt                 # Cargo does nothing here if an earlier run built it, but it fetches the crates that stage 2 needs
stage 0 prepare
stage 1 first
stage 2 second
stage 3 third
stage 4 optimized
stage 5 optimized

diff --recursive --brief build/stage4 build/stage5
install build/stage5/rattle build/rattle
now "Stages 4 and 5 are equal"
(cd build && sha256sum rattle | tee SHA256SUMS)
if [ "$(cut -d' ' -f1 build/SHA256SUMS)" = "$KNOWN" ]; then
  now "The SHA-256 is the one that other builds of this commit report"
else
  echo "::warning::The SHA-256 differs from the one that other builds of this commit report, $KNOWN"
fi
