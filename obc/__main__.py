"""python -m obc [--port N]: play in a browser on this computer, at http://127.0.0.1:8000."""

import argparse

import uvicorn

from obc.server.app import create_app
from obc.server.store import Store


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m obc")
    parser.add_argument("--port", type=int, default=8000)
    port = parser.parse_args(argv).port
    uvicorn.run(create_app(Store("saves.db")), host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()
