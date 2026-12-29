"""Route PhotoSpruce commands without loading the viewer or models at startup."""

import sys
from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    """Run a command with arguments excluding the program name and return its exit code."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("metrics", "report"):
        from .history import main as history

        return history(argv[1:], markdown=argv[0] == "report")
    if argv[:1] == ["lab"]:
        from .lab.__main__ import main as lab

        return lab(argv[1:])
    if argv[:1] == ["review"]:
        from .presentation.review import main as review

        return review(argv[1:])
    if argv[:1] == ["collection"]:
        from .cli import collection

        return collection(argv[1:])
    if argv == ["web"]:
        from .presentation.server import main as serve

        serve()
        return 0

    from .cli import photos

    return photos(argv)
