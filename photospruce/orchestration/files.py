"""Select safe collection paths, scan a source tree and publish completed files."""

import os
import shutil
import tempfile
from argparse import Namespace
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import NoReturn

from ..constants import GENERATED_SUFFIXES, INPUTS

STATE = ".photospruce"
PACKAGES = (".photoslibrary", ".photolibrary", ".aplibrary", ".app", ".bundle", ".framework")


def linked(path: Path) -> bool:
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def scan(root: Path, *, recursive: bool = True) -> Iterator[Path]:
    """Yield relative photo paths in stable order, skipping links and managed folders."""

    def fail(exc: OSError) -> NoReturn:
        raise exc

    for folder, dirs, names in os.walk(root, onerror=fail):
        base = Path(folder)
        if not recursive:
            dirs.clear()
        dirs[:] = sorted(
            d
            for d in dirs
            if not d.startswith(".")
            and not d.lower().endswith(PACKAGES)
            and not linked(base / d)
            and not (base / d / STATE).exists()
        )
        for name in sorted(names):
            p = base / name
            if (
                not name.startswith(".")
                and p.suffix.lower() in INPUTS
                and not p.stem.lower().endswith(GENERATED_SUFFIXES)
                and not linked(p)
                and p.is_file()
            ):
                yield p.relative_to(root)


def signature(path: Path) -> str:
    stat = path.stat()
    return f"{stat.st_size}:{stat.st_mtime_ns}"


def destination(root: Path, relative: Path) -> Path:
    """Create the output subdirectories while checking every component for links."""
    path = root
    for part in relative.parent.parts:
        path /= part
        if linked(path):
            raise ValueError(f"Linked destination: {path}")
        path.mkdir(exist_ok=True)
    return path / relative.name


def publish(path: Path, writer: Callable[[Path], None]) -> None:
    """Publish only complete files, without replacing existing destinations."""
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".spruce-") as folder:
        staged = Path(folder) / path.name
        writer(staged)
        try:
            os.link(staged, path)
        except FileExistsError:
            raise
        except OSError:
            # Some removable/network volumes lack hard links. Exclusive creation
            # still protects existing files, even when another writer races us.
            with staged.open("rb") as src, path.open("xb") as dst:
                try:
                    shutil.copyfileobj(src, dst)
                except BaseException:
                    dst.close()
                    path.unlink(missing_ok=True)
                    raise


def roots(args: Namespace) -> tuple[Path, Path]:
    """Resolve disjoint source and output trees before creating any job files."""
    root = args.source.resolve(strict=True)
    if (
        not root.is_dir()
        or linked(args.source)
        or (root / STATE).exists()
        or any(p.name.lower().endswith(PACKAGES) for p in (root, *root.parents))
    ):
        raise ValueError("Choose a regular source folder outside managed libraries")
    suffix = " - Enhanced" if args.mode == "fast" else "-enhanced-" + args.correction
    if getattr(args, "upscale", False):
        suffix += "-2x"
    destination_root = args.output_dir or root.with_name(root.name + suffix)
    if linked(destination_root):
        raise ValueError("Choose a destination folder instead of a link")
    out = destination_root.resolve()
    if any(p.name.lower().endswith(PACKAGES) for p in (out, *out.parents)):
        raise ValueError("Choose a destination outside managed libraries")
    if out == root or out in root.parents or root in out.parents:
        raise ValueError("Source and destination must be separate trees")
    return root, out
