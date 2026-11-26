"""Build the reproducible public source distribution from the release manifest."""
import json
import os
import tempfile
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VERSION = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
NAME = "agent-dispatch-console-" + VERSION


def source_files():
    paths = []
    for line in (ROOT / "SOURCE-MANIFEST").read_text(encoding="utf-8").splitlines():
        name = line.strip()
        if not name or name.startswith("#"):
            continue
        relative = Path(name)
        path = ROOT / relative
        if relative.is_absolute() or ".." in relative.parts or path.resolve() != path:
            raise ValueError("Invalid manifest path: " + name)
        if not path.is_file() or path in paths or name.endswith(".zip"):
            raise ValueError("Missing, repeated or nested archive: " + name)
        paths.append(path)
    return sorted(paths)


def main():
    destination = ROOT / "public" / "downloads" / (NAME + ".zip")
    entries = source_files()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
        temporary = Path(handle.name)
    try:
        with zipfile.ZipFile(temporary, "w") as bundle:
            for path in entries:
                member = zipfile.ZipInfo(
                    NAME + "/" + path.relative_to(ROOT).as_posix(),
                    date_time=(2026, 11, 26, 0, 0, 0),
                )
                member.create_system = 3
                member.external_attr = 0o100644 << 16
                # Store sources uncompressed to keep identical bytes across zlib versions.
                bundle.writestr(member, path.read_bytes(), compress_type=zipfile.ZIP_STORED)
        temporary.chmod(0o644)
        os.replace(temporary, destination)
    finally:
        if temporary.exists():
            temporary.unlink()
    print(destination.relative_to(ROOT))


if __name__ == "__main__":
    main()
