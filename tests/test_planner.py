"""Regression tests for live Gemini interpretations of broad ordering requests."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from twiggy.agent import parse, merge_model_constraints, merge_constraints

text="Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I am vegetarian"
local=parse(text)
# Exact undesirable model choices observed in the hosted smoke test.
model={"query":"spicy","max_spice":5,"quantity":1,"diet":"veg","exclude_allergens":["peanut"]}
merged=merge_model_constraints(text,local,model)
assert "query" not in merged
assert "max_spice" not in merged
assert merged["min_spice"]==4
assert merged["max_total"]==300 and merged["max_eta"]==30
assert merged["exclude_allergens"]==["peanut"]
assert merge_constraints({},merged)["min_spice"]==4
assert "max_total" not in parse("Find a meal within 30 minutes")
model={"query":"prawn curry","diet":"nonveg","exclude_allergens":["dairy"]}
merged=merge_model_constraints("Find vegetarian dosa without peanuts",parse("Find vegetarian dosa without peanuts"),model)
assert merged["query"]=="dosa" and merged["diet"]=="veg"
assert set(merged["exclude_allergens"])=={"peanut","dairy"}
print("PASS planner regression tests")
