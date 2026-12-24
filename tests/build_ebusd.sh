#!/bin/sh
# Builds a released ebusd from its source: tests/build_ebusd.sh VERSION DIRECTORY
# The binary ends up in DIRECTORY/ebusd. Needs git, cmake, g++ and libmosquitto-dev (for MQTT).
set -eu
version=${1:?version, for example 26.1}
target=${2:?directory to build in}

mkdir -p "$target"
rm -rf "$target/source" "$target/build"
git clone --quiet --depth 1 --branch "$version" https://github.com/john30/ebusd "$target/source"
# 23.3 uses the fixed-width integer types without including <cstdint>, which compilers since GCC 13 no longer forgive
cmake -S "$target/source" -B "$target/build" -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS="-include cstdint" > "$target/cmake.log"
if ! grep -q "MQTT enabled" "$target/cmake.log"; then
    echo "ebusd would be built without MQTT: install libmosquitto-dev" >&2
    exit 1
fi
cmake --build "$target/build" --parallel "$(nproc)" > "$target/build.log" 2>&1 || { tail -n 40 "$target/build.log" >&2; exit 1; }
cp "$target/build/src/ebusd/ebusd" "$target/ebusd"
"$target/ebusd" --version
