"""The computer-run great powers. Importing any part of this lets them answer offers."""

from obc.bots.bot import respond_to_proposal, why_not_accept
from obc.engine import diplomacy

diplomacy.set_responder(respond_to_proposal)
diplomacy.refusal_reason_hook = why_not_accept
