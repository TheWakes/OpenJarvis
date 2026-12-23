"""Regression tests for deterministic Windows x64 Ollama staging."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "frontend/src-tauri/scripts"
TARGET = "x86_64-pc-windows-msvc"


def pe(machine: int) -> bytes:
    header = bytearray(128)
    header[:2] = b"MZ"
    struct.pack_into("<I", header, 0x3C, 64)
    header[64:68] = b"PE\0\0"
    struct.pack_into("<H", header, 68, machine)
    return bytes(header)


@pytest.fixture
def staging(tmp_path: Path):
    scripts = tmp_path / "src-tauri/scripts"
    scripts.mkdir(parents=True)
    shutil.copy2(SCRIPTS / "download-ollama.sh", scripts)
    shutil.copy2(SCRIPTS / "verify-windows-runtime.py", scripts)
    manifests = tmp_path / "src-tauri/runtime-manifests"
    manifests.mkdir()
    manifest = manifests / "windows-x64.json"
    shutil.copy2(SCRIPTS / "../runtime-manifests/windows-x64.json", manifest)

    archive = tmp_path / "ollama.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("ollama.exe", pe(0x8664))
        bundle.writestr("root.dll", pe(0x8664))
        bundle.writestr("LICENSE", b"license notice")
        bundle.writestr("lib/ollama/llama-server.exe", pe(0x8664))
        bundle.writestr("lib/ollama/ggml-cpu.dll", pe(0x8664))
    data = json.loads(manifest.read_text())
    data["archive_sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
    data["archive_url"] = "https://example.invalid/ollama-windows-amd64.zip"
    manifest.write_text(json.dumps(data))

    stubs = tmp_path / "stubs"
    stubs.mkdir()
    curl = stubs / "curl"
    curl.write_text(
        '#!/bin/bash\nwhile [ "$1" != "-o" ]; do shift; done\n'
        'cp "$TEST_ARCHIVE" "$2"\n'
    )
    curl.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
        "TEST_ARCHIVE": str(archive),
    }
    return tmp_path, archive, env, manifest


def run_stage(staging, archive: Path | None = None):
    root, _, env, _ = staging
    return subprocess.run(
        ["bash", str(root / "src-tauri/scripts/download-ollama.sh"), TARGET],
        env=env,
        capture_output=True,
        text=True,
    )


def rewrite_archive(staging, files: dict[str, bytes]) -> None:
    _, archive, _, manifest = staging
    with zipfile.ZipFile(archive, "w") as bundle:
        for name, content in files.items():
            bundle.writestr(name, content)
    data = json.loads(manifest.read_text())
    data["archive_sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(data))


def test_successful_verified_staging(staging):
    result = run_stage(staging)
    assert result.returncode == 0, result.stdout + result.stderr


def test_hash_mismatch_fails_closed(staging):
    _, _, _, manifest = staging
    data = json.loads(manifest.read_text())
    data["archive_sha256"] = "0" * 64
    manifest.write_text(json.dumps(data))
    result = run_stage(staging)
    assert result.returncode != 0
    assert "SHA-256 mismatch" in result.stderr


def test_missing_runtime_dll_fails_closed(staging):
    rewrite_archive(
        staging,
        {
            "ollama.exe": pe(0x8664),
            "lib/ollama/llama-server.exe": pe(0x8664),
        },
    )
    result = run_stage(staging)
    assert result.returncode != 0
    assert "required runtime glob" in result.stdout


def test_wrong_architecture_fails_closed(staging):
    rewrite_archive(
        staging,
        {
            "ollama.exe": pe(0x8664),
            "lib/ollama/llama-server.exe": pe(0xAA64),
            "lib/ollama/ggml-cpu.dll": pe(0x8664),
        },
    )
    result = run_stage(staging)
    assert result.returncode != 0
    assert "unexpected PE architecture" in result.stdout


def test_missing_llama_server_fails_closed(staging):
    rewrite_archive(
        staging,
        {
            "ollama.exe": pe(0x8664),
            "lib/ollama/ggml-cpu.dll": pe(0x8664),
        },
    )
    result = run_stage(staging)
    assert result.returncode != 0
    assert "required runtime file" in result.stdout


def test_stale_cache_is_restaged(staging):
    root, _, env, _ = staging
    binaries = root / "src-tauri/binaries"
    binaries.mkdir(parents=True)
    (binaries / f"ollama-{TARGET}.exe").write_bytes(b"stale")
    result = run_stage(staging)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (binaries / f"ollama-{TARGET}.exe").read_bytes() == pe(0x8664)


def test_unexpected_runtime_file_fails_closed(staging):
    rewrite_archive(
        staging,
        {
            "ollama.exe": pe(0x8664),
            "lib/ollama/llama-server.exe": pe(0x8664),
            "lib/ollama/ggml-cpu.dll": pe(0x8664),
            "lib/ollama/unexpected.dat": b"unexpected",
        },
    )
    result = run_stage(staging)
    assert result.returncode != 0
    assert "unexpected runtime files" in result.stdout
