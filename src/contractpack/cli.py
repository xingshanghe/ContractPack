"""Command line entry point.

0.0.1 is a name-reservation placeholder: subcommands are registered so the CLI shape is
stable, but they exit with a clear message until the first functional release (0.1.0).
"""

from __future__ import annotations

import argparse

from contractpack import __version__

_COMMANDS = ("parse", "package", "trace", "replay", "verify")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="contractpack",
        description="Structure-first, evidence-anchored parsing engine for large contracts.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"contractpack {__version__}",
    )
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    for name in _COMMANDS:
        p = sub.add_parser(name, help="reserved; available from 0.1.0")
        p.add_argument("args", nargs="*")

    ns = parser.parse_args(argv)

    if ns.command is not None:
        parser.error(
            f"'{ns.command}' is not implemented in {__version__}; "
            "the first functional release is 0.1.0"
        )

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
