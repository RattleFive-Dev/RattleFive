#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# check.sh COMPILER CRATE FOLDER: has a built Rattle compiler check one crate from crates.io.
#
# crates/CRATE holds the version, the SHA-256, the Bazel target and a file that the source includes, if any. The crate's own source goes in
# unchanged. Bazel compiles and proves it, and its unit tests, but nothing here runs any of its code.
set -euo pipefail
COMMIT=3237c1496bb7566637d2bacf51c67d8c984d4e56
KNOWN=f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0
compiler=$(realpath "$1") crate=$2 work=$3
here=$(cd "$(dirname "$0")" && pwd)
[[ "$crate" =~ ^[a-z0-9_-]+$ ]] && [ -f "$here/crates/$crate/BUILD.bazel" ] || { echo "no such crate here: $crate" >&2; exit 2; }
read -r version sum target extra < "$here/crates/$crate/version"

got=$(sha256sum "$compiler" | cut -d' ' -f1)
echo "compiler $got"
[ "$got" = "$KNOWN" ] || { echo "this is not the compiler that other builds of $COMMIT report, $KNOWN" >&2; exit 3; }

mkdir -p "$work"
work=$(cd "$work" && pwd)
curl -fsSL --retry 3 -o "$work/crate.tar.gz" "https://static.crates.io/crates/$crate/$crate-$version.crate"
echo "$sum  $work/crate.tar.gz" | sha256sum -c - > /dev/null
echo "crate    $crate $version $sum"
rm -rf "$work/package" && mkdir "$work/package"
tar -xzf "$work/crate.tar.gz" -C "$work/package" --strip-components=1 --no-same-owner "$crate-$version/src" ${extra:+"$crate-$version/$extra"}
[ -z "$(find "$work/package" -type l -o -name 'BUILD*' -o -name '*.bazel')" ] || { echo "unexpected files in the crate" >&2; exit 4; }
cp "$here/crates/$crate/BUILD.bazel" "$work/package/"
[ -z "${PREPARE_ONLY:-}" ] || exit 0

src=$work/rattle-src
if [ ! -d "$src/.git" ]; then
  git init -q "$src"
  git -C "$src" remote add origin https://github.com/anthropics/rattle
  git -C "$src" fetch -q --depth 1 origin "$COMMIT"
  git -C "$src" checkout -q --detach FETCH_HEAD
fi
[ "$(git -C "$src" rev-parse HEAD)" = "$COMMIT" ]
install -D "$compiler" "$src/rattle/build/rattle"
rm -rf "$src/rattle/job" && cp -r "$work/package" "$src/rattle/job"
cd "$src/rattle"

# Rattle's own example first: if it fails, the setup is wrong and the crate hasn't been judged.
echo "[$(date -u +%H:%M:%S)] Rattle's own example"
bazel build --color=no --curses=no --show_progress_rate_limit=60 //tests/programs/cat || { echo "RESULT setup failed"; exit 5; }
echo "[$(date -u +%H:%M:%S)] $crate"
status=0
bazel build --color=no --curses=no --show_progress_rate_limit=60 "//job:$target" 2>&1 | tee "$work/check.log" || status=$?
echo "[$(date -u +%H:%M:%S)] RESULT $crate $version: bazel exit $status"
exit "$status"
