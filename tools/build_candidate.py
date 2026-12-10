"""Build the standalone developer-preview ZIP from a trusted checkout."""
import argparse
import hashlib
import stat
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parent.parent
FILES = (
    "README.md", "PROTOCOL.md", "SCENARIOS.md", "LICENSE", "NOTICE", "RELEASE-NOTES.md", "VERSION",
    ".gitattributes", ".gitignore",
    "CHANGELOG.md", "CONTRIBUTING.md", "MW4-HANDOFF.md",
    "emulators/__init__.py", "emulators/tenmicron.py",
    "examples/start-linux.sh", "examples/start-windows.cmd", "compat/native_probe_smoke.py",
    "compat/mw4_components_smoke.py", "compat/pointing_check.py",
    "tests/test_tenmicron_emulator.py", "tests/test_candidate_packaging.py",
    "tools/build_candidate.py",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    output = parser.parse_args().output
    inputs = {}
    for name in sorted(FILES):
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"invalid candidate input: {name}")
        path = ROOT
        for part in relative.parts:
            path = path / part
            if path.is_symlink() or (path.exists() and
                    getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise ValueError(f"symlink or reparse point in candidate input: {name}")
        if not path.is_file() or not path.resolve().is_relative_to(ROOT):
            raise ValueError(f"missing or outside candidate input: {name}")
        inputs[name] = path.read_bytes()
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in inputs.items():
            info = zipfile.ZipInfo("10micron-candidate/" + name, (2020, 1, 1, 0, 0, 0))
            info.create_system = 3  # Canonical Unix creator for the fixed POSIX modes on every host.
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    with output.open("rb") as stream:
        print(f"{hashlib.file_digest(stream, 'sha256').hexdigest()}  {output}")


if __name__ == "__main__":
    main()
