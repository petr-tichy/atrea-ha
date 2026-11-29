"""Copy the atrea_modbus library into the integration (it is not on PyPI).

    python scripts/sync_library.py [path/to/atrea-modbus]   # copy
    python scripts/sync_library.py --check [path]            # exit 1 if the copy differs

The library's own repository stays the source of truth; never edit the vendored copy.
"""

from __future__ import annotations

import filecmp
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent.parent
TARGET = HERE / "custom_components" / "atrea" / "atrea_modbus"


def files(root: Path) -> list[Path]:
    return sorted(
        p.relative_to(root)
        for p in root.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"
    )


def main(argv: list[str]) -> int:
    check = "--check" in argv
    args = [a for a in argv if not a.startswith("--")]
    source = Path(args[0]) if args else HERE.parent / "atrea-modbus"
    source = source / "src" / "atrea_modbus" if (source / "src").exists() else source
    if not (source / "__init__.py").exists():
        print(f"no atrea_modbus package at {source}", file=sys.stderr)
        return 2
    if check:
        wanted, have = files(source), files(TARGET) if TARGET.exists() else []
        same = wanted == have and all(
            filecmp.cmp(source / f, TARGET / f, shallow=False) for f in wanted
        )
        print("vendored library is up to date" if same else "vendored library differs")
        return 0 if same else 1
    if TARGET.exists():
        shutil.rmtree(TARGET)
    shutil.copytree(source, TARGET, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    print(f"copied {len(files(TARGET))} files from {source} to {TARGET}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
