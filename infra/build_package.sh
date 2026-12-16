#!/bin/sh
set -eu

build_dir=$(mktemp -d)
trap 'rm -rf "$build_dir"' EXIT
docker buildx build --platform linux/amd64 --target function-package \
  --output "type=local,dest=$build_dir" "$SOURCE_DIR"
python3 - "$build_dir" "$PACKAGE_PATH" <<'PY'
import sys
import zipfile
from pathlib import Path

source, archive = map(Path, sys.argv[1:])
archive.parent.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as package:
    for file in sorted(source.rglob("*")):
        if file.is_file():
            package.write(file, file.relative_to(source))

if archive.stat().st_size >= 128 * 1024 * 1024:
    raise SystemExit("Cloud Functions deployment ZIP exceeds 128 MiB")
PY
