#!/usr/bin/env bash
# Build the programs into .omc/bin. Keep executable output out of the ledger and git.
# omc-core: everything (Rattle, or the same source through rustc). omc-open: the small Rust launcher. omc-rules: only the whole-number rules.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
dest="${OMC_BIN_DIR:-$root/.omc/bin}"
mode="${1:-rattle}"
mkdir -p "$dest"
stage="$(mktemp -d "$dest/.build.XXXXXXXX")"
trap 'rm -r -- "$stage"' EXIT
mkdir "$stage/rust"
cp "$root"/native/src/*.rt "$stage/"
cp "$root"/native/src/*.rs "$stage/rust/"
cd "$stage"
# One source. rustc reads the Rust dialect without the Rattle attribute.
for f in *.rt; do sed '/^#!\[dialect(Rust)\]$/d' "$f" >"rust/${f%.rt}.rs"; done
case "$mode" in
rattle)
    home="${RATTLE_HOME:?Set RATTLE_HOME to the compiler and library directory}"
    [[ "$home" == /* ]] || { echo 'RATTLE_HOME must be absolute' >&2; exit 2; }
    ln -s "$home/library" library
    compile() { # source, program
        "$home/build/rattle" build --unproved -O3 --threads 1 --crate-name program --output "$2" \
          --library-crates core,os,access,heap,global,alloc,std core=library/core/src/lib.rt os=library/os/src/lib.rt,core \
          access=library/access/src/lib.rt,core,os heap=library/heap/src/lib.rt,core,access,os global=library/global/src/lib.rt,core \
          alloc=library/alloc/src/lib.rt,core,global std=library/std/src/lib.rt,core,access,alloc,global,heap,os program="$1.rt",core,std
    }
    ;;
portable) compile() { rustc --edition=2021 -O -C overflow-checks=on "rust/$1.rs" -o "$2"; } ;;
*) echo 'usage: bash native/build.sh [rattle|portable]' >&2; exit 2 ;;
esac
if [[ ${2:-} == connect-check ]]; then
    cp "$root/connect/recovery/"{policy,check}.rt .
    cp policy.rt rust/policy.rs
    sed '/^#!\[dialect(Rust)\]$/d' check.rt >rust/check.rs
    compile check connect-check
    mv -T connect-check "$dest/connect-check"
    exit
fi
compile main omc-core & core=$!
compile rules omc-rules & rules=$!
rustc --edition=2021 -O rust/launch.rs -o omc-open
wait $core
wait $rules
printf '%s\n' "$mode" > compiler
[[ "$(printf 'version\nquorum 4\n' | ./omc-rules)" == $'1\n1 3' ]]
[[ "$(OMC_ROOT="$root" ./omc-open show 001)" == *"theorem total_reverse"* ]] # needs neither OpenSSL nor Lean
for f in omc-core omc-rules omc-open compiler; do mv -T "$f" "$dest/$f"; done
printf 'omc-open (%s) %s\n' "$mode" "$dest/omc-open"
