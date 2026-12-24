#!/usr/bin/env bash
#
# Download the Ollama binary for the target platform and place it
# in the Tauri binaries/ directory so it can be bundled as an
# externalBin sidecar.
#
# Usage:
#   ./download-ollama.sh                  # auto-detect current platform
#   ./download-ollama.sh aarch64-apple-darwin
#   ./download-ollama.sh universal-apple-darwin
#   ./download-ollama.sh x86_64-unknown-linux-gnu
#   ./download-ollama.sh aarch64-pc-windows-msvc
#
# Ollama distributes platform binaries as archives (.tgz / .tar.zst).
# This script downloads, extracts the `ollama` CLI binary, renames it
# to the Tauri target-triple convention, and places it under
# frontend/src-tauri/binaries/.

set -euo pipefail

BINARIES_DIR="$(cd "$(dirname "$0")/../binaries" 2>/dev/null && pwd || echo "$(dirname "$0")/../binaries")"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$BINARIES_DIR"

# Determine target triple
if [ "${1:-}" != "" ]; then
    TARGET="$1"
else
    ARCH="$(uname -m)"
    OS="$(uname -s)"
    case "$OS" in
        Darwin)
            case "$ARCH" in
                arm64)  TARGET="aarch64-apple-darwin" ;;
                x86_64) TARGET="x86_64-apple-darwin" ;;
                *)      echo "Unsupported arch: $ARCH"; exit 1 ;;
            esac
            ;;
        Linux)
            case "$ARCH" in
                x86_64)  TARGET="x86_64-unknown-linux-gnu" ;;
                aarch64) TARGET="aarch64-unknown-linux-gnu" ;;
                *)       echo "Unsupported arch: $ARCH"; exit 1 ;;
            esac
            ;;
        MINGW*|MSYS*|CYGWIN*|Windows_NT)
            # Git Bash can report x86_64 when running under emulation on ARM.
            case "${PROCESSOR_ARCHITEW6432:-${PROCESSOR_ARCHITECTURE:-$ARCH}}" in
                ARM64|arm64|aarch64) TARGET="aarch64-pc-windows-msvc" ;;
                AMD64|amd64|x86_64) TARGET="x86_64-pc-windows-msvc" ;;
                *) echo "Unsupported Windows arch: $ARCH"; exit 1 ;;
            esac
            ;;
        *)
            echo "Unsupported OS: $OS"; exit 1 ;;
    esac
fi

echo "Target triple: $TARGET"

# Tauri externalBin naming: <name>-<target-triple>[.exe]
SUFFIX=""
case "$TARGET" in
    *windows*) SUFFIX=".exe" ;;
esac
OUT_FILE="$BINARIES_DIR/ollama-${TARGET}${SUFFIX}"
RUNTIME_DIR="$BINARIES_DIR/ollama-runtime-${TARGET}"
CACHE_DIGEST_FILE="$BINARIES_DIR/ollama-runtime-${TARGET}.sha256"
MANIFEST_FILE="$SCRIPT_DIR/../runtime-manifests/windows-x64.json"
VERIFY_SCRIPT="$SCRIPT_DIR/verify-windows-runtime.py"

if command -v python >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python)"
elif command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python3)"
else
    PYTHON_BIN=""
fi

manifest_value() {
    if [ -z "$PYTHON_BIN" ] || [ ! -f "$MANIFEST_FILE" ]; then
        echo "Python and the Windows x64 runtime manifest are required for deterministic staging." >&2
        exit 1
    fi
    "$PYTHON_BIN" -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))[sys.argv[2]])' \
        "$MANIFEST_FILE" "$1"
}

sha256_file() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | awk '{print tolower($1)}'
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 "$1" | awk '{print tolower($1)}'
    else
        echo "No SHA-256 utility is available." >&2
        exit 1
    fi
}

if [ "$TARGET" = "x86_64-pc-windows-msvc" ] && [ -z "$PYTHON_BIN" ]; then
    echo "Python is required for deterministic Windows x64 runtime validation." >&2
    exit 1
fi

# Windows inference also needs the archive's DLLs and lib/ollama runners.
if [ "$TARGET" = "x86_64-pc-windows-msvc" ]; then
    EXPECTED_SHA256="$(manifest_value archive_sha256)"
fi

if [ -f "$OUT_FILE" ] && { [ "$SUFFIX" != ".exe" ] || [ -d "$RUNTIME_DIR/lib/ollama" ]; }; then
    if [ "$TARGET" = "x86_64-pc-windows-msvc" ]; then
        CACHED_SHA256=""
        if [ -f "$CACHE_DIGEST_FILE" ]; then
            CACHED_SHA256="$(grep -o '"archive_sha256": "[^"]*"' "$CACHE_DIGEST_FILE" | sed 's/.*"archive_sha256": "//; s/"$//' || true)"
        fi
        if [ "$CACHED_SHA256" = "$(printf '%s' "$EXPECTED_SHA256" | tr '[:upper:]' '[:lower:]')" ] \
            && "$PYTHON_BIN" "$VERIFY_SCRIPT" --sidecar "$OUT_FILE" --runtime "$RUNTIME_DIR" \
                --manifest "$MANIFEST_FILE" --cache-metadata "$CACHE_DIGEST_FILE"; then
            echo "Already exists with authenticated provenance and passed manifest validation: $OUT_FILE"
            exit 0
        fi
        echo "Existing Windows x64 runtime is missing authenticated provenance or failed validation; restaging." >&2
        rm -f "$OUT_FILE"
        rm -rf "$RUNTIME_DIR"
        rm -f "$CACHE_DIGEST_FILE"
    else
        echo "Already exists: $OUT_FILE"
        echo "Delete it first to re-download."
        exit 0
    fi
fi

# Map target triple to Ollama release asset
case "$TARGET" in
    *apple-darwin)
        RELEASE_URL="https://github.com/ollama/ollama/releases/latest/download"
        ASSET_URL="${RELEASE_URL}/ollama-darwin.tgz"
        ARCHIVE_TYPE="tgz"
        ;;
    x86_64-unknown-linux-gnu)
        RELEASE_URL="https://github.com/ollama/ollama/releases/latest/download"
        ASSET_URL="${RELEASE_URL}/ollama-linux-amd64.tar.zst"
        ARCHIVE_TYPE="zst"
        ;;
    aarch64-unknown-linux-gnu)
        RELEASE_URL="https://github.com/ollama/ollama/releases/latest/download"
        ASSET_URL="${RELEASE_URL}/ollama-linux-arm64.tar.zst"
        ARCHIVE_TYPE="zst"
        ;;
    x86_64-pc-windows-msvc)
        ASSET_URL="$(manifest_value archive_url)"
        EXPECTED_SHA256="$(manifest_value archive_sha256)"
        ARCHIVE_TYPE="zip"
        ;;
    aarch64-pc-windows-msvc)
        RELEASE_URL="https://github.com/ollama/ollama/releases/latest/download"
        ASSET_URL="${RELEASE_URL}/ollama-windows-arm64.zip"
        ARCHIVE_TYPE="zip"
        ;;
    *)
        echo "No Ollama binary mapping for target: $TARGET"
        exit 1
        ;;
esac

OLLAMA_TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$OLLAMA_TMP_DIR"' EXIT

echo "Downloading: $ASSET_URL"
ARCHIVE_FILE="$OLLAMA_TMP_DIR/ollama-archive"
curl -fSL --progress-bar "$ASSET_URL" -o "$ARCHIVE_FILE"
if [ "$TARGET" = "x86_64-pc-windows-msvc" ]; then
    ACTUAL_SHA256="$(sha256_file "$ARCHIVE_FILE")"
    if [ "$ACTUAL_SHA256" != "$(printf '%s' "$EXPECTED_SHA256" | tr '[:upper:]' '[:lower:]')" ]; then
        echo "Archive SHA-256 mismatch: expected $EXPECTED_SHA256, got $ACTUAL_SHA256" >&2
        exit 1
    fi
    echo "Verified archive SHA-256: $ACTUAL_SHA256"
    if ! "$PYTHON_BIN" "$VERIFY_SCRIPT" --archive "$ARCHIVE_FILE"; then
        echo "Archive ZIP safety validation failed." >&2
        exit 1
    fi
fi

echo "Extracting..."
case "$ARCHIVE_TYPE" in
    tgz)
        tar xzf "$ARCHIVE_FILE" -C "$OLLAMA_TMP_DIR"
        ;;
    zst)
        if command -v zstd &>/dev/null; then
            zstd -d "$ARCHIVE_FILE" -o "$OLLAMA_TMP_DIR/ollama.tar" --quiet
            tar xf "$OLLAMA_TMP_DIR/ollama.tar" -C "$OLLAMA_TMP_DIR"
        else
            echo "zstd not found. Install with: brew install zstd (macOS) or apt install zstd (Linux)"
            exit 1
        fi
        ;;
    zip)
        windows_root="${SYSTEMROOT:-${SystemRoot:-}}"
        if command -v unzip &>/dev/null; then
            unzip -q "$ARCHIVE_FILE" -d "$OLLAMA_TMP_DIR"
        elif [ -n "$windows_root" ] && [ -x "$windows_root/System32/tar.exe" ]; then
            # Windows ships bsdtar with ZIP support. Git Bash may shadow it with GNU tar.
            "$windows_root/System32/tar.exe" -xf "$ARCHIVE_FILE" -C "$OLLAMA_TMP_DIR"
        else
            echo "Extracting Ollama's Windows ZIP requires unzip or Windows tar.exe." >&2
            exit 1
        fi
        ;;
esac

# Find the ollama binary in the extracted contents
OLLAMA_BIN=""
for candidate in "$OLLAMA_TMP_DIR/bin/ollama" "$OLLAMA_TMP_DIR/ollama" "$OLLAMA_TMP_DIR/ollama.exe"; do
    if [ -f "$candidate" ]; then
        OLLAMA_BIN="$candidate"
        break
    fi
done

if [ -z "$OLLAMA_BIN" ]; then
    echo "Could not find ollama binary in archive. Contents:"
    find "$OLLAMA_TMP_DIR" -type f | head -20
    exit 1
fi

# Tauri's universal macOS bundle needs both architectures in a single sidecar.
if [ "$TARGET" = "universal-apple-darwin" ]; then
    if ! lipo "$OLLAMA_BIN" -verify_arch arm64 x86_64; then
        echo "Ollama's darwin archive does not contain a universal arm64+x86_64 binary"
        exit 1
    fi
fi

if [ "$SUFFIX" = ".exe" ]; then
    if [ ! -d "$OLLAMA_TMP_DIR/lib/ollama" ]; then
        echo "Windows Ollama archive is missing its lib/ollama inference runtime"
        exit 1
    fi
    # Preserve the release layout beside the renamed sidecar. The release
    # config maps this directory beside the installed ollama.exe.
    rm -rf "$RUNTIME_DIR"
    mkdir -p "$RUNTIME_DIR"
    for resource in "$OLLAMA_TMP_DIR"/*; do
        case "$(basename "$resource")" in
            ollama.exe|ollama-archive) continue ;;
        esac
        cp -R "$resource" "$RUNTIME_DIR/"
    done
fi

cp "$OLLAMA_BIN" "$OUT_FILE"
chmod +x "$OUT_FILE"
if [ "$TARGET" = "x86_64-pc-windows-msvc" ]; then
    "$PYTHON_BIN" "$VERIFY_SCRIPT" --sidecar "$OUT_FILE" --runtime "$RUNTIME_DIR" \
        --manifest "$MANIFEST_FILE" --cache-metadata "$CACHE_DIGEST_FILE" --write-cache
fi

echo "Saved to: $OUT_FILE"
ls -lh "$OUT_FILE"
echo "Done."
