"""Command-line entry point for ALPURIS OS."""

import argparse
import os
from typing import Optional, Sequence


def main(argv: Optional[Sequence[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Run the ALPURIS OS metropolis dashboard")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", 9090)), help="HTTP port")
    parser.add_argument(
        "--host",
        default=os.environ.get("HOST", "127.0.0.1"),
        help="Bind address (default: 127.0.0.1; use 0.0.0.0 only behind trusted network controls)",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=float(os.environ.get("TICK_INTERVAL_SEC", 3.5)),
        help="Simulation tick interval in seconds",
    )
    parser.add_argument("--no-auto", action="store_true", help="Start with autonomous runner paused")
    args = parser.parse_args(argv)

    # Import only after argument parsing so `alpuris --help` is fast and side-effect free.
    from server import run_server

    run_server(port=args.port, host=args.host, interval=args.interval, auto=not args.no_auto)


if __name__ == "__main__":
    main()
