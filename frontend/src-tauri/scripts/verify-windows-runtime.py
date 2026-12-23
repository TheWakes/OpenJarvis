"""Validate a staged Windows Ollama runtime without executing binaries."""

from __future__ import annotations

import argparse
import fnmatch
import json
import struct
from pathlib import Path


def _pe_machine(path: Path) -> int:
    data = path.read_bytes()
    if len(data) < 70 or data[:2] != b"MZ":
        raise ValueError(f"invalid DOS header: {path}")
    pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
    if pe_offset < 0 or pe_offset + 6 > len(data):
        raise ValueError(f"invalid PE offset: {path}")
    if data[pe_offset : pe_offset + 4] != b"PE\0\0":
        raise ValueError(f"invalid PE signature: {path}")
    return struct.unpack_from("<H", data, pe_offset + 4)[0]


def _relative_files(root: Path) -> list[str]:
    return sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file()
    )


def _matches(path: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)


def validate(sidecar: Path, runtime: Path, manifest_path: Path) -> None:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected_machine = int(manifest["pe_machine"], 16)
    if not sidecar.is_file():
        raise ValueError(f"missing sidecar: {sidecar}")
    if _pe_machine(sidecar) != expected_machine:
        raise ValueError(f"unexpected PE architecture: {sidecar}")
    if not runtime.is_dir():
        raise ValueError(f"missing runtime directory: {runtime}")

    files = _relative_files(runtime)
    allowed = manifest["allowed_runtime_globs"]
    unexpected = [path for path in files if not _matches(path, allowed)]
    if unexpected:
        raise ValueError(f"unexpected runtime files: {', '.join(unexpected)}")

    for required in manifest["required_runtime_files"]:
        path = runtime / required
        if not path.is_file():
            raise ValueError(f"missing required runtime file: {required}")

    for pattern in manifest["required_runtime_globs"]:
        if not any(_matches(path, [pattern]) for path in files):
            raise ValueError(f"missing required runtime glob: {pattern}")

    for relative in files:
        path = runtime / relative
        if path.suffix.lower() in {".dll", ".exe"}:
            if _pe_machine(path) != expected_machine:
                raise ValueError(f"unexpected PE architecture: {path}")

    server = runtime / "lib/ollama/llama-server.exe"
    if _pe_machine(server) != expected_machine:
        raise ValueError(f"unexpected PE architecture: {server}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sidecar", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()
    try:
        validate(args.sidecar, args.runtime, args.manifest)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"runtime validation failed: {exc}")
        return 1
    print("Windows x64 Ollama runtime validated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
