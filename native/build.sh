#!/usr/bin/env bash
# Build one local rules program. Keep executable output out of the ledger and git.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
dest="${OMC_RULES_DIR:-$root/.omc/bin}"
mkdir -p "$dest"
stage="$(mktemp -d "$dest/.rules.XXXXXXXX")"
trap 'rm -r -- "$stage"' EXIT
cp "$root"/native/src/*.rt "$stage/"
(
    cd "$stage"
    case "${1:-rattle}" in
    rattle)
        home="${RATTLE_HOME:?Set RATTLE_HOME to the compiler and library directory}"
        [[ "$home" == /* ]] || { echo 'RATTLE_HOME must be absolute' >&2; exit 2; }
        ln -s "$home/library" library
        "$home/build/rattle" build --unproved -O3 --threads 1 --crate-name omc_rules --output rules \
          --library-crates core,os,access,heap,global,alloc,std core=library/core/src/lib.rt os=library/os/src/lib.rt,core \
          access=library/access/src/lib.rt,core,os heap=library/heap/src/lib.rt,core,access,os global=library/global/src/lib.rt,core \
          alloc=library/alloc/src/lib.rt,core,global std=library/std/src/lib.rt,core,access,alloc,global,heap,os omc_rules=main.rt,core,std
        ;;
    portable)
        # One source. The portable compiler consumes the Rust dialect without the Rattle attribute.
        for f in *.rt; do sed '/^#!\[dialect(Rust)\]$/d' "$f" >"${f%.rt}.rs"; done
        rustc --edition=2021 -O -C overflow-checks=on main.rs -o rules
        ;;
    *) echo 'usage: bash native/build.sh [rattle|portable]' >&2; exit 2 ;;
    esac
    printf '%s\n' "${1:-rattle}" > compiler
    [[ "$(printf 'version\nquorum 4\n' | ./rules)" == $'1\n1 3' ]]
)
mv -T "$stage/rules" "$dest/omc-rules"
mv -T "$stage/compiler" "$dest/compiler"
printf 'omc-rules (%s) %s\n' "${1:-rattle}" "$dest/omc-rules"
