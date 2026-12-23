"""Exercise ARM64 sidecar staging and reject incorrectly labelled executables."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "frontend/src-tauri/scripts"
ARM_TARGET = "aarch64-pc-windows-msvc"
X64_TARGET = "x86_64-pc-windows-msvc"


def bash_command(path: Path) -> list[str]:
    """Use Git Bash on Windows, whose native path handling is supported."""
    resolved = str(path.resolve())
    if os.name != "nt":
        return ["bash", resolved]
    candidates = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Git/bin/bash.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Git/bin/bash.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return [str(candidate), resolved]
    return ["bash", resolved]


def bash_search_path(path: str) -> str:
    if os.name != "nt":
        return path
    converted = []
    for entry in path.split(os.pathsep):
        drive, tail = os.path.splitdrive(entry)
        if drive:
            entry = f"/{drive[0].lower()}{tail.replace(os.sep, '/')}"
        else:
            entry = entry.replace(os.sep, "/")
        converted.append(entry)
    return ":".join(converted)


def pe_executable(machine: int) -> bytes:
    header = bytearray(128)
    header[:2] = b"MZ"
    struct.pack_into("<I", header, 0x3C, 64)
    header[64:68] = b"PE\0\0"
    struct.pack_into("<H", header, 68, machine)
    return bytes(header)


@pytest.fixture
def sidecar_download(tmp_path):
    """Use a real ZIP with a stubbed network, preserving extraction behavior."""
    scripts = tmp_path / "src-tauri/scripts"
    scripts.mkdir(parents=True)
    script = scripts / "download-ollama.sh"
    shutil.copy2(SCRIPTS / script.name, script)
    shutil.copy2(
        SCRIPTS / "verify-windows-runtime.py",
        scripts / "verify-windows-runtime.py",
    )
    manifests = tmp_path / "src-tauri/runtime-manifests"
    manifests.mkdir()
    manifest = manifests / "windows-x64.json"
    shutil.copy2(SCRIPTS / "../runtime-manifests/windows-x64.json", manifest)
    archive = tmp_path / "ollama.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("ollama.exe", pe_executable(0xAA64))
        bundle.writestr("root.dll", b"root runtime")
        bundle.writestr("LICENSE", b"license notice")
        bundle.writestr("lib/ollama/llama-server.exe", pe_executable(0xAA64))
        bundle.writestr("lib/ollama/ggml-cpu.dll", b"CPU runtime")
    data = json.loads(manifest.read_text())
    data["archive_sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(data))
    stubs = tmp_path / "stubs"
    stubs.mkdir(exist_ok=True)
    curl = stubs / "curl"
    curl.write_text(
        '#!/bin/bash\nfor arg in "$@"; do\n'
        '  case "$arg" in https:*) printf "%s" "$arg" > "$TEST_URL";; esac\n'
        'done\nwhile [ "$1" != "-o" ]; do shift; done\n'
        'cp "$TEST_ARCHIVE" "$2"\n'
    )
    curl.chmod(0o755)
    uname = stubs / "uname"
    uname.write_text(
        '#!/bin/bash\ncase "$1" in -m) echo x86_64;; -s) echo MINGW64_NT;; esac\n'
    )
    uname.chmod(0o755)
    bash_env = stubs / "bash-env"
    bash_env.write_text(
        'curl() { for arg in "$@"; do case "$arg" in '
        'https:*) printf "%s" "$arg" > "$TEST_URL";; esac; done; '
        'while [ "$1" != "-o" ]; do shift; done; '
        'cp "$TEST_ARCHIVE" "$2"; }\n'
        'uname() { case "$1" in -m) echo x86_64;; '
        '-s) echo MINGW64_NT;; esac; }\n'
    )
    env = {
        **os.environ,
        "PATH": (
            f"{bash_search_path(str(stubs))}:"
            f"{bash_search_path(os.environ['PATH'])}"
        ),
        "BASH_ENV": str(bash_env),
        "TEST_ARCHIVE": str(archive),
        "TEST_URL": str(tmp_path / "url"),
        "PROCESSOR_ARCHITECTURE": "AMD64",
        "PROCESSOR_ARCHITEW6432": "ARM64",
    }
    return script, archive, env


def download(script, env, *args):
    if args and args[0] == X64_TARGET:
        archive = Path(env["TEST_ARCHIVE"])
        with zipfile.ZipFile(archive) as bundle:
            names = set(bundle.namelist())
        if "lib/ollama/llama-server.exe" in names:
            with zipfile.ZipFile(archive, "w") as bundle:
                bundle.writestr("ollama.exe", pe_executable(0x8664))
                bundle.writestr("root.dll", pe_executable(0x8664))
                bundle.writestr("LICENSE", b"license notice")
                bundle.writestr(
                    "lib/ollama/llama-server.exe", pe_executable(0x8664)
                )
                bundle.writestr("lib/ollama/ggml-cpu.dll", pe_executable(0x8664))
        manifest = script.parent.parent / "runtime-manifests/windows-x64.json"
        data = json.loads(manifest.read_text())
        data["archive_sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
        manifest.write_text(json.dumps(data))
    return subprocess.run(
        [*bash_command(script), *args], env=env, capture_output=True, text=True
    )


@pytest.mark.parametrize("explicit_target", [True, False])
def test_stages_arm64_runtime_even_from_emulated_git_bash(
    sidecar_download, explicit_target
):
    script, _, env = sidecar_download
    result = download(script, env, *([ARM_TARGET] if explicit_target else []))
    assert result.returncode == 0, result.stderr
    assert Path(env["TEST_URL"]).read_text().endswith("/ollama-windows-arm64.zip")
    binaries = script.parent.parent / "binaries"
    runtime = binaries / f"ollama-runtime-{ARM_TARGET}"
    assert (binaries / f"ollama-{ARM_TARGET}.exe").read_bytes() == pe_executable(0xAA64)
    assert (runtime / "root.dll").read_bytes() == b"root runtime"
    assert (runtime / "LICENSE").read_bytes() == b"license notice"
    assert (runtime / "lib/ollama/ggml-cpu.dll").read_bytes() == b"CPU runtime"
    assert not (runtime / "ollama.exe").exists()


@pytest.mark.parametrize("target", [ARM_TARGET, X64_TARGET])
def test_rejects_windows_archive_without_inference_runtime(sidecar_download, target):
    script, archive, env = sidecar_download
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("ollama.exe", pe_executable(0xAA64))
    result = download(script, env, target)
    assert result.returncode != 0
    assert "missing its lib/ollama" in result.stdout
    assert not (script.parent.parent / "binaries" / f"ollama-{target}.exe").exists()


def test_stages_arm64_runtime_without_unzip(sidecar_download, tmp_path):
    script, _, env = sidecar_download
    stubs = tmp_path / "stubs"
    stubs.mkdir(exist_ok=True)
    git_usr_bin = (
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git/usr/bin"
    )
    for tool in (
        "bash",
        "basename",
        "chmod",
        "cp",
        "dirname",
        "ls",
        "mkdir",
        "mktemp",
        "rm",
    ):
        tool_path = shutil.which(tool) or shutil.which(tool, path=str(git_usr_bin))
        assert tool_path is not None, f"required Git Bash tool is unavailable: {tool}"
        tool_stub = stubs / tool
        if os.name == "nt":
            shutil.copy2(tool_path, tool_stub)
        else:
            tool_stub.symlink_to(tool_path)
    env["PATH"] = str(stubs)
    env["SYSTEMROOT"] = str(tmp_path / "Windows root")
    env["TEST_PYTHON"] = sys.executable
    tar = Path(env["SYSTEMROOT"]) / "System32" / "tar.exe"
    tar.parent.mkdir(parents=True)
    tar.write_text(
        "#!/bin/bash\n"
        '[[ "$1" == -xf && "$3" == -C ]] || exit 1\n'
        'exec "$TEST_PYTHON" -m zipfile -e "$2" "$4"\n'
    )
    tar.chmod(0o755)

    result = download(script, env, ARM_TARGET)
    assert result.returncode == 0, result.stderr
    binaries = script.parent.parent / "binaries"
    assert (binaries / f"ollama-{ARM_TARGET}.exe").read_bytes() == pe_executable(0xAA64)
    runtime = binaries / f"ollama-runtime-{ARM_TARGET}"
    assert (runtime / "lib/ollama/ggml-cpu.dll").read_bytes() == b"CPU runtime"


@pytest.mark.parametrize("target", [ARM_TARGET, X64_TARGET])
def test_old_binary_only_cache_is_restaged(sidecar_download, target):
    script, _, env = sidecar_download
    binaries = script.parent.parent / "binaries"
    binaries.mkdir()
    binary = binaries / f"ollama-{target}.exe"
    binary.write_bytes(b"old incomplete cache")
    result = download(script, env, target)
    assert result.returncode == 0, result.stderr
    expected_machine = 0xAA64 if target == ARM_TARGET else 0x8664
    assert binary.read_bytes() == pe_executable(expected_machine)
    assert (binaries / f"ollama-runtime-{target}/lib/ollama/llama-server.exe").is_file()


def test_explicit_x64_target_wins_over_arm_host(sidecar_download):
    script, archive, env = sidecar_download
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("ollama.exe", pe_executable(0x8664))
        bundle.writestr("root.dll", b"root runtime")
        bundle.writestr("lib/ollama/llama-server.exe", pe_executable(0x8664))
        bundle.writestr("lib/ollama/ggml-cpu.dll", b"CPU runtime")
    result = download(script, env, X64_TARGET)
    assert result.returncode == 0, result.stderr
    assert Path(env["TEST_URL"]).read_text().endswith("/ollama-windows-amd64.zip")
    binaries = script.parent.parent / "binaries"
    runtime = binaries / f"ollama-runtime-{X64_TARGET}"
    assert (binaries / f"ollama-{X64_TARGET}.exe").read_bytes() == pe_executable(0x8664)
    assert (runtime / "root.dll").read_bytes() == pe_executable(0x8664)
    assert (runtime / "lib/ollama/llama-server.exe").read_bytes() == pe_executable(
        0x8664
    )
    assert (runtime / "lib/ollama/ggml-cpu.dll").read_bytes() == pe_executable(0x8664)
    assert not (runtime / "ollama.exe").exists()


@pytest.mark.parametrize(
    ("payload", "valid"),
    [
        (pe_executable(0xAA64), True),
        (pe_executable(0x8664), False),
        (b"not a PE", False),
    ],
)
def test_arm64_check_reads_machine_type(tmp_path, payload, valid):
    executable = tmp_path / "ollama.exe"
    executable.write_bytes(payload)
    result = subprocess.run(
        ["node", str(SCRIPTS / "verify-arm64-pe.mjs"), str(executable)],
        capture_output=True,
        text=True,
    )
    assert (result.returncode == 0) is valid, result.stderr
