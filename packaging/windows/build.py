"""Build a portable Windows x64 ZIP using the official embedded CPython runtime."""

import argparse
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[2]
VERSION = "3.13.9"
RUNTIME_URL = f"https://www.python.org/ftp/python/{VERSION}/python-{VERSION}-embed-amd64.zip"
RUNTIME_SHA256 = "91d828c2da3a029b41699e918674a0cb379c02cf20dab9c501306885f837402a"
ARCHIVE_NAME = "casik-windows-x64.zip"


def build(output: Path, runtime_zip: Path | None) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    artifact = output / ARCHIVE_NAME
    with TemporaryDirectory(dir=output) as temp:
        workspace = Path(temp)
        if runtime_zip is None:
            runtime_zip = workspace / "python.zip"
            with urlopen(RUNTIME_URL, timeout=30) as source, runtime_zip.open("wb") as destination:
                shutil.copyfileobj(source, destination)
        with runtime_zip.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != RUNTIME_SHA256:
                raise ValueError("Embedded Python SHA-256 mismatch")
        bundle = workspace / "casik"
        runtime = bundle / "runtime"
        runtime.mkdir(parents=True)
        with ZipFile(runtime_zip) as archive:
            archive.extractall(runtime)
        (runtime / "python313._pth").write_text(
            "python313.zip\n.\n..\nsite-packages\nimport site\n", encoding="ascii",
        )
        subprocess.run([
            sys.executable, "-m", "pip", "install", "--only-binary=:all:",
            "--platform", "win_amd64", "--implementation", "cp", "--python-version", "3.13", "--abi", "cp313",
            "--target", str(runtime / "site-packages"), "--no-compile", "-r", str(ROOT / "requirements.txt"),
        ], check=True)
        for name in ("backend/app", "backend/alembic", "frontend/public"):
            shutil.copytree(ROOT / name, bundle / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        (bundle / "scripts").mkdir()
        shutil.copy2(ROOT / "scripts/manage.py", bundle / "scripts/manage.py")
        for name in ("LICENSE", "README.md", ".env.example"):
            shutil.copy2(ROOT / name, bundle / name)
        shutil.copytree(ROOT / "docs", bundle / "docs")
        shutil.copy2(ROOT / "packaging/windows/Start.bat", bundle / "Start.bat")
        with ZipFile(artifact, "w", compression=ZIP_DEFLATED) as archive:
            for path in sorted(bundle.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(bundle))
    with artifact.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    artifact.with_suffix(".zip.sha256").write_text(f"{checksum}  {artifact.name}\n", encoding="ascii")
    return artifact


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--runtime-zip", type=Path)
    args = parser.parse_args()
    print(build(args.output.resolve(), args.runtime_zip))
