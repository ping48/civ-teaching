"""Saved games, one row each in an SQLite file, the whole state as JSON."""

import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime

from obc.engine.state import GameState

_TABLE = """CREATE TABLE IF NOT EXISTS games (
    id TEXT PRIMARY KEY, player TEXT NOT NULL, date TEXT NOT NULL,
    phase TEXT NOT NULL, updated TEXT NOT NULL, state TEXT NOT NULL)"""


class DamagedSave(Exception):
    """What is stored for the game is not a state of it."""


class Store:
    def __init__(self, path: str = "saves.db"):
        self.path = path
        with self._database() as db:
            db.execute(_TABLE)

    def create(self, state: GameState) -> str:
        """Save a new game and return its id."""
        game_id = uuid.uuid4().hex[:12]
        with self._database() as db:
            db.execute("INSERT INTO games VALUES (?, ?, ?, ?, ?, ?)", (game_id, *_row(state)))
        return game_id

    def load(self, game_id: str) -> GameState:
        with self._database() as db:
            row = db.execute("SELECT state FROM games WHERE id = ?", (game_id,)).fetchone()
        if row is None:
            raise KeyError(game_id)
        try:
            return GameState.from_dict(json.loads(row[0]))
        except (ValueError, TypeError, LookupError, AttributeError) as error:
            raise DamagedSave(game_id) from error

    def save(self, game_id: str, state: GameState) -> None:
        with self._database() as db:
            changed = db.execute(
                "UPDATE games SET player = ?, date = ?, phase = ?, updated = ?, state = ? "
                "WHERE id = ?", (*_row(state), game_id)).rowcount
        if not changed:
            raise KeyError(game_id)

    def list(self) -> list[dict]:
        """The saved games, the latest played first."""
        columns = ("id", "player", "date", "phase", "updated")
        with self._database() as db:
            rows = db.execute(f"SELECT {', '.join(columns)} FROM games ORDER BY updated DESC")
            return [dict(zip(columns, row)) for row in rows]

    @contextmanager
    def _database(self) -> Iterator[sqlite3.Connection]:
        """A connection for one transaction; each thread of the server gets its own."""
        with closing(sqlite3.connect(self.path)) as db, db:
            yield db


def _row(state: GameState) -> tuple[str, str, str, str, str]:
    return (state.player, state.date, state.phase, datetime.now(UTC).isoformat(),
            json.dumps(state.to_dict()))
