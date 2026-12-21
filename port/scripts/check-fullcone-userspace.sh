#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
set -eu
PORT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
TREE=$(realpath "${1:?Usage: check-fullcone-userspace.sh openwrt-tree}")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

prepare_package() {
    name=$1
    recipe=$TREE/package/$2/$name/Makefile
    version=$(sed -n 's/^PKG_VERSION:=//p' "$recipe")
    hash=$(sed -n 's/^PKG_HASH:=//p' "$recipe")
    archive=$work/$name-$version.tar.xz
    curl -fLsS --retry 3 --max-time 60 \
        "https://netfilter.org/projects/$name/files/$name-$version.tar.xz" -o "$archive"
    printf '%s  %s\n' "$hash" "$archive" | sha256sum -c -
    mkdir "$work/$name"
    tar -xf "$archive" --strip-components=1 -C "$work/$name"
    cd "$work/$name"
    patch --fuzz=0 -p1 < "$PORT/fullcone/$name.patch"
    autoreconf -fi
}

prepare_package libnftnl libs
# Make callback signature mismatches fatal even when the host GCC only warns.
CFLAGS="-O2 -Werror=incompatible-pointer-types" ./configure --prefix="$work/install" --libdir="$work/install/lib"
make -j"$(nproc)"
make install

prepare_package nftables network/utils
export PKG_CONFIG_PATH="$work/install/lib/pkgconfig"
export LD_LIBRARY_PATH="$work/install/lib"
./configure --disable-man-doc --disable-debug --disable-python --with-mini-gmp --without-cli --with-json
make -j"$(nproc)"
src/nft --version
