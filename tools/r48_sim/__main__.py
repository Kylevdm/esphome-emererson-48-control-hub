"""Print timed synthetic frames; no transport options."""

from argparse import ArgumentParser

from .profile import PROFILES
from .scenarios import SCENARIOS, render


def main(argv: list[str] | None = None) -> None:
    parser = ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list", help="list scenario names")
    run = commands.add_parser("run", help="print a synthetic scenario")
    run.add_argument("name", choices=SCENARIOS)
    run.add_argument("--profile", choices=PROFILES, default="default")
    args = parser.parse_args(argv)
    if args.action == "list":
        print("\n".join(SCENARIOS))
    else:
        print(render(args.name, args.profile), end="")


if __name__ == "__main__":
    main()
