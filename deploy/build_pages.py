"""Package only the public catalog and the browser Python runtime for Cloudflare Pages."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

from rpkclust.catalog import SOURCES


def build() -> None:
    """Add the worker, pinned Pyodide distribution and verified NumPy wheel to Vite's output."""
    out = Path("dist-cloudflare")
    runtime = Path("node_modules/pyodide")
    py = out / "python"
    py.mkdir(exist_ok=True)
    for name in ("pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"):
        shutil.copyfile(runtime / name, py / name)
    version = json.loads((runtime / "package.json").read_text(encoding="utf-8"))["version"]
    numpy = json.loads((py / "pyodide-lock.json").read_text(encoding="utf-8"))["packages"]["numpy"]
    wheel = runtime / numpy["file_name"]
    if not wheel.exists():
        with urlopen(f"https://cdn.jsdelivr.net/pyodide/v{version}/full/{wheel.name}", timeout=90) as response:
            data = response.read()
    else:
        data = wheel.read_bytes()
    if hashlib.sha256(data).hexdigest() != numpy["sha256"]:
        raise ValueError("NumPy wheel does not match pyodide-lock.json")
    (py / wheel.name).write_bytes(data)

    files = set(subprocess.check_output(["git", "ls-files", "rpkclust/*.py"], text=True).splitlines())
    # Include the link decoders in local builds before their first commit, without bundling other untracked code.
    files.update({"rpkclust/io/linklayer.py", "rpkclust/eval/linklayer.py", "rpkclust/io/dli_catalog.json"})
    with ZipFile(out / "rpkclust.zip", "w", ZIP_DEFLATED) as archive:
        for path in sorted(files):
            archive.write(path)
        archive.write("data/iti/README.md")
        archive.write("data/linklayer/README.md")
        for source in SOURCES.values():
            for item in source["datasets"]:
                archive.write(item["file"])
    for name in ("runner.js", "_headers"):
        shutil.copyfile(Path("deploy") / name, out / name)


if __name__ == "__main__":
    build()
