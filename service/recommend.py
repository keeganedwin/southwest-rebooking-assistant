"""Ask the model for one rebooking per cancelled booking.

The rules (planner.py) decide which rebookings are allowed; the model picks one of them.
Its answer is checked, and anything outside the allowed list is refused.
The prompt is prompts/rebooking.md. Passenger names are never sent.
"""
import json
from datetime import datetime
from pathlib import Path

import llm

PROMPT_FILE = Path(__file__).resolve().parent / "prompts" / "rebooking.md"
OPTIONS_PER_BOOKING = 8
BOOKING_FIELDS = ["booking_id", "party_size", "origin_airport", "destination_airport",
                  "scheduled_departure", "earliest_acceptable_departure", "fare_class",
                  "waiver_eligible", "has_checked_bags", "needs_wheelchair_assist",
                  "travels_with_infant", "loyalty_tier", "onward_connection_flight_no",
                  "hotel_voucher_issued", "agent_note"]


def candidates(result):
    """The options the model may choose from. One flight always ranks above a split."""
    single = [o for o in result["options"] if len(o["flights"]) == 1]
    return {chr(ord("A") + i): o for i, o in enumerate(single or result["options"])}


def with_weekday(text):
    return f"{text} ({datetime.fromisoformat(text):%A})"


def request_for(booking, result, options):
    return json.dumps({
        "booking": {k: booking[k] for k in BOOKING_FIELDS if k in booking},
        "options": [{
            "id": key, "label": o["label"], "fare": o["fare"], "warnings": o["warnings"],
            "flights": [{**f, "departs": with_weekday(f["departs"]),
                         "arrives": with_weekday(f["arrives"])} for f in o["flights"]],
        } for key, o in options.items()],
        "why_no_options": result["reasons"],
    }, default=str)


def read_answer(text, options):
    """The model's JSON answer. Raises ValueError if it breaks a rule."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON in the reply")
    answer = json.loads(text[start:end + 1])
    choice = answer.get("option_id")
    if choice is not None and choice not in options:
        raise ValueError(f"option_id {choice!r} is not one of the options")
    reason, checks = answer.get("reason"), answer.get("agent_checks", [])
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("reason is missing")
    if not isinstance(checks, list):
        raise ValueError("agent_checks must be a list")
    return {"option_id": choice, "reason": reason.strip(), "note_met": answer.get("note_met"),
            "agent_checks": [str(c) for c in checks]}


def fallback(options, why, chosen_by):
    """The rules' first choice, clearly marked as not chosen by the model."""
    return {"option": next(iter(options.values()), None), "reason": why, "note_met": None,
            "agent_checks": [], "chosen_by": chosen_by}


def recommend(booking, result, ask=None):
    """One recommendation for one cancelled booking, from the model."""
    ask = ask or llm.ask
    options = candidates(result)
    system = PROMPT_FILE.read_text()
    request = request_for(booking, result, options)
    message = request
    for _ in range(2):
        try:
            answer = read_answer(ask(system, message), options)
        except llm.ModelError as error:
            if error.status in llm.FATAL:
                raise  # A bad key or no credit affects every booking: stop and say so.
            return fallback(options, "The model did not answer; this is the rules' first choice.",
                            "rules (model unavailable)")
        except ValueError as problem:
            message = f"{request}\n\nYour last reply was rejected: {problem}. Reply with only the JSON."
            continue
        return {"option": options.get(answer.pop("option_id")), **answer,
                "chosen_by": llm.model_name()}
    return fallback(options, "The model's answer broke the rules; this is the rules' first choice.",
                    "rules (model answer rejected)")
