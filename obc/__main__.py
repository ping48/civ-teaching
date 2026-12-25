"""python -m obc: play in a browser on this computer, at http://127.0.0.1:8000."""

import uvicorn

from obc.server.app import create_app
from obc.server.store import Store


def main() -> None:
    uvicorn.run(create_app(Store("saves.db")), host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
