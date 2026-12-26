"""The HTTP API, and the client's files at the root.

A request loads its game from the store, lets the engine act on it and saves it
again. One lock per game keeps two requests from doing so at once.
"""

import os
import secrets
import threading
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import Scope

import obc.bots  # noqa: F401 -- lets the computer powers answer offers
from obc.bots.bot import crisis_choice, take_bot_turn
from obc.engine import movement, realwar, turn
from obc.engine.actions import IllegalAction, apply_action, parse_action
from obc.engine.content import load_json
from obc.engine.fog import visible_hexes
from obc.engine.state import GameState, Unit
from obc.server.store import DamagedSave, Store
from obc.server.view import game_view, visible_events

WEB_DIR = Path(__file__).parent.parent / "web"


class NewGame(BaseModel):
    player: str
    seed: int | None = None


class EndTurn(BaseModel):
    turn: int


class ClientFiles(StaticFiles):
    """The client's files, which the browser may keep but must ask about every time:
    after an update, old and new modules do not work together."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


class Refused(Exception):
    def __init__(self, status: int, reason: str):
        self.status, self.reason = status, reason


def create_app(store: Store) -> FastAPI:
    # The pages FastAPI makes about an API load scripts from the internet.
    app = FastAPI(title="Over by Christmas", docs_url=None, redoc_url=None, openapi_url=None)
    # Else a web page elsewhere could reach the games by pointing its own name at this computer.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    locks: dict[str, threading.Lock] = {}
    app.state.locks = locks

    def lock(game_id: str) -> threading.Lock:
        if game_id not in locks:
            load(game_id)  # an unknown game gets a 404, and no lock
        return locks.setdefault(game_id, threading.Lock())

    def load(game_id: str) -> GameState:
        try:
            return store.load(game_id)
        except KeyError:
            raise Refused(404, "There is no such saved game.") from None
        except DamagedSave:
            raise Refused(500, "This saved game is damaged and cannot be opened.") from None

    def load_with_army(game_id: str, unit_id: str) -> tuple[GameState, Unit]:
        """The game, and one of the player's armies in it."""
        with lock(game_id):
            state = load(game_id)
        unit = state.units.get(unit_id)
        if unit is None or unit.owner != state.player:
            raise Refused(404, "You have no such army.")
        return state, unit

    @app.exception_handler(Refused)
    def refused(request: Request, error: Refused) -> JSONResponse:
        return JSONResponse({"error": error.reason}, error.status)

    @app.exception_handler(IllegalAction)
    def illegal(request: Request, error: IllegalAction) -> JSONResponse:
        return JSONResponse({"error": str(error)}, 400)

    @app.exception_handler(RequestValidationError)
    def malformed(request: Request, error: RequestValidationError) -> JSONResponse:
        first = error.errors()[0]
        where = ".".join(map(str, first["loc"]))  # such as body.turn
        return JSONResponse(
            {"error": f"The request was not understood. {where}: {first['msg']}."}, 400)

    @app.exception_handler(HTTPException)
    def refused_by_the_framework(request: Request, error: HTTPException) -> JSONResponse:
        return JSONResponse({"error": error.detail}, error.status_code, error.headers)

    @app.get("/api/countries")
    def countries() -> list[dict]:
        briefings = load_json("briefings.json")["countries"]
        return [{"id": cid, "name": entry["name"], "briefing": briefings[cid]["text"]}
                for cid, entry in load_json("countries.json")["countries"].items()
                if entry["playable"]]

    @app.post("/api/games")
    def create(game: NewGame) -> dict:
        if game.player not in {country["id"] for country in countries()}:
            raise Refused(400, "That country cannot be played.")
        seed = secrets.randbelow(2**31) if game.seed is None else game.seed
        return {"id": store.create(turn.new_game(game.player, seed))}

    @app.get("/api/games")
    def games() -> list[dict]:
        return store.list()

    @app.get("/api/games/{game_id}")
    def view(game_id: str) -> dict:
        with lock(game_id):
            return game_view(load(game_id))

    @app.get("/api/games/{game_id}/reachable/{unit_id}")
    def reachable(game_id: str, unit_id: str) -> list[tuple[int, int]]:
        state, _ = load_with_army(game_id, unit_id)
        if state.phase != "war":
            return []
        return sorted(movement.reachable(state, unit_id, visible_hexes(state, state.player)))

    @app.get("/api/games/{game_id}/rail/{unit_id}")
    def rail(game_id: str, unit_id: str) -> list[tuple[int, int]]:
        """The cities the army could be sent to by train."""
        state, unit = load_with_army(game_id, unit_id)
        if state.phase != "war":
            return []
        return movement.rail_destinations(state, unit, visible_hexes(state, state.player))

    @app.get("/api/games/{game_id}/realwar/{month}")
    def real_month(game_id: str, month: str) -> dict:
        """What really happened in a month that is over in the game, as the view tells it of
        the last one. The differences are only known for that one, and left empty."""
        with lock(game_id):
            state = load(game_id)
        if month not in realwar.months() or state.phase == "crisis":
            raise Refused(404, "There is no account of that month.")
        if month not in realwar.months_over(state):
            raise Refused(404, "That month is not over yet.")
        return realwar.realwar_for(month, state.player) | {"month": month, "divergences": []}

    @app.post("/api/games/{game_id}/actions")
    def act(game_id: str, action: dict) -> dict:
        with lock(game_id):
            state = load(game_id)
            events = apply_action(state, state.player, parse_action(action))
            # The player's choice is the last one a step of the crisis waits for.
            if state.phase == "crisis":
                events += turn.continue_crisis(state, crisis_choice)
            store.save(game_id, state)
            return {"events": visible_events(state, events), "view": game_view(state)}

    @app.post("/api/games/{game_id}/end-turn")
    def end_turn(game_id: str, ending: EndTurn, fast: int | None = None) -> dict:
        """End the month. For trying things out, and only with OBC_DEBUG=1 set, ?fast=N
        ends N months in a row, or as many as there are until the game is over."""
        if fast is not None and os.environ.get("OBC_DEBUG") != "1":
            raise Refused(404, "Not Found")
        if fast is not None and fast < 1:
            raise Refused(400, "Only one month or more can be ended.")
        with lock(game_id):
            state = load(game_id)
            if ending.turn != state.turn:
                raise Refused(409, "That month has already ended.")
            events = turn.end_turn(state, take_bot_turn)
            for _ in range((fast or 1) - 1):
                if state.phase == "ended":
                    break
                events += turn.end_turn(state, take_bot_turn)
            store.save(game_id, state)
            return {"events": visible_events(state, events), "view": game_view(state)}

    app.mount("/", ClientFiles(directory=WEB_DIR, html=True))
    return app
