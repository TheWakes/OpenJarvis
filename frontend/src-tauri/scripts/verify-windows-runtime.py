"""Validate a staged Windows Ollama runtime without executing binaries."""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import re
import struct
import zipfile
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
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"symbolic link is not allowed: {path}")
    return sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and not path.is_symlink()
    )


def _matches(path: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_archive(archive: Path) -> None:
    seen: set[str] = set()
    with zipfile.ZipFile(archive) as bundle:
        for info in bundle.infolist():
            name = info.filename
            if not name or "\\" in name:
                raise ValueError(f"invalid ZIP entry path: {name!r}")
            if name in seen:
                raise ValueError(f"duplicate ZIP entry: {name}")
            seen.add(name)
            if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
                raise ValueError(f"absolute ZIP entry path: {name}")
            parts = [part for part in name.rstrip("/").split("/") if part]
            if any(part == ".." for part in parts):
                raise ValueError(f"ZIP path traversal: {name}")
            mode = (info.external_attr >> 16) & 0xFFFF
            entry_type = mode & 0o170000
            if entry_type not in (0, 0o100000, 0o040000):
                raise ValueError(f"unsupported ZIP entry type: {name}")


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


def validate_cache(
    sidecar: Path, runtime: Path, manifest_path: Path, metadata_path: Path
) -> None:
    validate(sidecar, runtime, manifest_path)
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if metadata.get("archive_sha256") != manifest["archive_sha256"].lower():
        raise ValueError("cache provenance does not match pinned archive")
    expected_files = {
        sidecar.name: sidecar,
        **{f"runtime/{relative}": runtime / relative for relative in _relative_files(runtime)},
    }
    if metadata.get("files") != {
        name: _sha256(path) for name, path in sorted(expected_files.items())
    }:
        raise ValueError("cached runtime file integrity mismatch")


def write_cache(
    sidecar: Path, runtime: Path, manifest_path: Path, metadata_path: Path
) -> None:
    validate(sidecar, runtime, manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = {
        sidecar.name: sidecar,
        **{f"runtime/{relative}": runtime / relative for relative in _relative_files(runtime)},
    }
    metadata_path.write_text(
        json.dumps(
            {
                "archive_sha256": manifest["archive_sha256"].lower(),
                "files": {
                    name: _sha256(path) for name, path in sorted(files.items())
                },
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--sidecar", type=Path)
    parser.add_argument("--runtime", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--cache-metadata", type=Path)
    parser.add_argument("--write-cache", action="store_true")
    args = parser.parse_args()
    try:
        if args.archive is not None:
            validate_archive(args.archive)
        if any(value is None for value in (args.sidecar, args.runtime, args.manifest)):
            if args.archive is None:
                parser.error("--sidecar, --runtime, and --manifest are required without --archive")
        else:
            if args.write_cache:
                if args.cache_metadata is None:
                    parser.error("--cache-metadata is required with --write-cache")
                write_cache(args.sidecar, args.runtime, args.manifest, args.cache_metadata)
            elif args.cache_metadata is not None:
                validate_cache(args.sidecar, args.runtime, args.manifest, args.cache_metadata)
            else:
                validate(args.sidecar, args.runtime, args.manifest)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"runtime validation failed: {exc}")
        return 1
    print("Windows x64 Ollama runtime validated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
