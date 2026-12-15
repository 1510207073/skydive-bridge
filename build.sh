#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
uv sync --frozen
app=.build/BridgeLab.app/Contents
mkdir -p "$app/MacOS"
swiftc -warnings-as-errors -O src/SkyAX.swift -o .build/sky-ax
swiftc -warnings-as-errors -O fixture/SkydiveFixture.swift -o "$app/MacOS/SkydiveFixture"
cp fixture/Info.plist "$app/Info.plist"
codesign --force --sign - .build/BridgeLab.app
