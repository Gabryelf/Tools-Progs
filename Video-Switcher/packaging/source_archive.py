"""Package application source and build information beside the Windows binaries."""

import sys
from importlib.metadata import distribution
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

project = Path(__file__).resolve().parents[1]
output = Path(sys.argv[1]).resolve()

with ZipFile(output, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
    for name in ("main.py", "build.ps1", "README.md", "requirements.txt"):
        archive.write(project / name, name)
    license_file = project / "LICENSE"
    archive.write(license_file if license_file.is_file() else project.parent / "LICENSE", "LICENSE")
    for folder in ("src", "packaging", "drivers"):
        for path in sorted((project / folder).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                archive.write(path, path.relative_to(project).as_posix())
    requirements = (project / "requirements.txt").read_text(encoding="utf-8").splitlines()
    for name in (requirement.split("==", 1)[0] for requirement in requirements if requirement.strip()):
        package = distribution(name)
        for file in package.files or ():
            if file.suffix.lower() not in ("", ".txt", ".md"):
                continue
            if file.name.lower().startswith(("license", "copying", "notice", "exception")):
                path = package.locate_file(file)
                if path.is_file():
                    archive.write(path, f"third-party/{name}/{file.as_posix()}")
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if python_license.is_file():
        archive.write(python_license, "third-party/python/LICENSE.txt")
