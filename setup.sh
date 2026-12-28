#!/usr/bin/env bash
# 참여에 필요한 것을 이 폴더의 .omc/ 안에만 준비하고 설정을 .omc/env.sh에 적습니다. sudo를 쓰지 않습니다.
# Prepares everything inside .omc/ (no sudo) and writes the settings to .omc/env.sh. Needs Linux; Lean goes to ~/.elan as usual.
set -euo pipefail
cd "$(dirname "$0")"
LEAN=4.34.1
SSL=3.5.10
SSL_SHA=809c73022dfbda5dc7c6c6908cb838d59cbbace61c02f4e6b5cbf0b3c456ca03
IMAGE=debian:trixie-slim
stop() { echo "멈춤 / stopped: $*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

[ "$(uname -s)" = Linux ] || stop "Linux에서만 됩니다 / Linux only"
have curl || stop "curl이 필요합니다 / curl is missing"
mkdir -p .omc
here=$PWD/.omc

echo "[1/4] Rust와 프로그램 / Rust and the programs"
have cc || stop "cc이(가) 필요합니다. Ubuntu/Debian: sudo apt install build-essential perl / cc is missing"
if ! have rustc; then
  export RUSTUP_HOME=$here/rustup CARGO_HOME=$here/cargo
  if [ ! -x "$CARGO_HOME/bin/rustc" ]; then
    echo "      Rust를 이 폴더의 .omc/에 넣습니다 / installing Rust into .omc/"
    curl -sSfL https://sh.rustup.rs -o "$here/rustup-init.sh"
    RUSTUP_INIT_SKIP_PATH_CHECK=yes sh "$here/rustup-init.sh" -y --no-modify-path --profile minimal --default-toolchain stable >"$here/rust-install.log" 2>&1 \
      || stop "Rust 설치 실패. .omc/rust-install.log를 보세요 / Rust install failed, see the log"
  fi
  PATH=$CARGO_HOME/bin:$PATH
fi
if [ -n "${RATTLE_HOME:-}" ]; then bash native/build.sh rattle
else
  echo "      Rattle 컴파일러가 없어 같은 소스를 Rust로 빌드합니다 / same source, built with Rust"
  bash native/build.sh portable
fi

echo "[2/4] OpenSSL (ML-DSA-65)"
signs() { have "$1" && "$1" genpkey -algorithm ML-DSA-65 -out /dev/null >/dev/null 2>&1; }
if signs "${OMC_OPENSSL:-openssl}"; then ssl=$(command -v "${OMC_OPENSSL:-openssl}")
else
  ssl=$here/openssl
  if ! signs "$ssl"; then
    for t in cc make perl tar sha256sum; do have $t || stop "$t 이(가) 필요합니다. Ubuntu/Debian: sudo apt install build-essential perl / $t is missing"; done
    echo "      설치된 것이 3.5보다 낮아 $SSL 을 빌드합니다. 느린 컴퓨터는 몇 분 걸립니다 / building $SSL, up to a few minutes"
    build=$(mktemp -d "$here/build.XXXXXX"); trap 'rm -rf "$build"' EXIT
    curl -sSfL -o "$build/ssl.tar.gz" "https://github.com/openssl/openssl/releases/download/openssl-$SSL/openssl-$SSL.tar.gz"
    echo "$SSL_SHA  $build/ssl.tar.gz" | sha256sum -c --quiet || stop "OpenSSL 파일이 원본과 다릅니다 / checksum mismatch"
    tar -xzf "$build/ssl.tar.gz" -C "$build"
    (cd "$build/openssl-$SSL" && ./Configure no-shared no-tests no-docs --prefix="$here/ssl" --openssldir="$here/ssl" && make -j"$(nproc)" build_programs) >"$here/openssl-build.log" 2>&1 \
      || stop "빌드 실패. .omc/openssl-build.log를 보세요 / build failed, see the log"
    cp "$build/openssl-$SSL/apps/openssl" "$ssl"
    signs "$ssl" || stop "새 OpenSSL이 ML-DSA-65를 만들지 못합니다 / the new OpenSSL cannot make ML-DSA-65 keys"
  fi
fi

echo "[3/4] Lean $LEAN"
lean=${ELAN_HOME:-$HOME/.elan}/toolchains/leanprover--lean4---v$LEAN/bin/lean
if [ ! -x "$lean" ]; then
  elan=$(command -v elan || echo "${ELAN_HOME:-$HOME/.elan}/bin/elan")
  if [ ! -x "$elan" ]; then
    curl -sSfL https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh -o "$here/elan-init.sh"
    sh "$here/elan-init.sh" -y --no-modify-path --default-toolchain none >/dev/null 2>&1 || stop "elan 설치 실패 / elan failed"
  fi
  "$elan" toolchain install "leanprover/lean4:v$LEAN" 2>&1 | tail -1
fi
[ -x "$lean" ] || stop "Lean $LEAN 을 찾지 못했습니다 / Lean was not found at $lean"

echo "[4/4] 격리 / sandbox"
export OMC_OPENSSL=$ssl OMC_LEAN=$lean
try() { OMC_SANDBOX=$1 .omc/bin/omc-open ready >"$here/sandbox-$1.log" 2>&1; }
if try bwrap; then box=bwrap
elif have docker && docker info >/dev/null 2>&1; then
  docker image inspect $IMAGE >/dev/null 2>&1 || docker pull -q $IMAGE
  try docker || stop "Docker 격리에서 Lean이 돌지 않습니다: $(tail -1 "$here/sandbox-docker.log")"
  box=docker
else
  stop "bwrap도 Docker도 쓸 수 없어 증명 검사가 안 됩니다. Docker를 설치하고 다시 실행하세요 / install Docker and run this again ($(tail -1 "$here/sandbox-bwrap.log"))"
fi
printf 'export OMC_OPENSSL=%q OMC_LEAN=%q OMC_SANDBOX=%q\nexport PATH=%q:"$PATH"\n' "$ssl" "$lean" "$box" "$here/bin" > .omc/env.sh
echo "준비 끝 / ready (sandbox: $box).  새 터미널마다 / in every new terminal:  . .omc/env.sh"
