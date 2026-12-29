#!/usr/bin/env bash
# Portable backend used by Connect. Only ABI annotations are added.
set -euo pipefail
cd "$(dirname "$0")"
dst=${1:-$PWD}
tmp=$(mktemp -d "$dst/.compile-XXXXXX")
trap 'rm -r -- "$tmp"' EXIT
if [[ -n ${RATTLE_HOME:-} ]]; then
    compiler="$RATTLE_HOME/build/rattle"
    echo "f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0  $compiler" | sha256sum -c --quiet
    "$compiler" mir --crate-name connect_policy --threads 1 --output "$tmp/policy.mir" policy.rt
    test -s "$tmp/policy.mir"
fi
sed 's/^pub fn /#[no_mangle]\npub extern "C" fn /' policy.rt > "$tmp/policy.rs"
rustc --edition=2021 --target wasm32-unknown-unknown --crate-type cdylib -C opt-level=2 \
    -C panic=abort -C overflow-checks=on -C strip=symbols "$tmp/policy.rs" -o "$tmp/policy.wasm"
mv "$tmp/policy.wasm" "$dst/policy.wasm"
