"""The rules of the game. Importing any part of it connects the war at sea to the economy."""

from obc.engine import economy, naval

economy.food_modifier_hook = naval.food_modifier
economy.industry_modifier_hook = naval.industry_modifier
