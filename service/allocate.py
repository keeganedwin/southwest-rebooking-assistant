"""Recommend one rebooking for every cancelled booking. Books nothing.

Usage: python3 allocate.py OUTPUT.csv [--rules-only]

For each booking the model picks one of the rebookings the rules allow (recommend.py).
--rules-only takes the rules' first choice instead and calls no model.
Reads bookings and flights from Supabase and takes seats only in memory, so no seat is
recommended twice. Time-critical booking notes are served first, then bookings in the
order their flights were cancelled.
The output names passengers: keep it out of the repository.
"""
import csv
import sys

from app import today
from db import DatabaseError, Supabase
from llm import ModelError, model_name
from planner import plan, priority, queue_order
from recommend import OPTIONS_PER_BOOKING, recommend

COLUMNS = ["order", "priority", "cancellation_time", "booking_id", "lead_passenger_name",
           "party_size", "route", "cancelled_flight_no", "earliest_acceptable_departure",
           "suggestion", "part", "new_flight", "departs", "seats_open_before", "seats_taken",
           "seats_left", "travellers", "fare", "booking_note", "chosen_by", "model_reason",
           "note_met", "agent_to_check"]


def rules_choice(booking, result):
    options = result["options"]
    return {"option": options[0] if options else None, "reason": "", "note_met": None,
            "agent_checks": [], "chosen_by": "rules"}


def allocate(bookings, flights, service_date, already_rebooked=(), choose=rules_choice):
    """One row per booking per flight. The inputs are not changed."""
    seats = {f["flight_no"]: dict(f) for f in flights}
    rows = []
    waiting = [b for b in bookings if b["booking_id"] not in already_rebooked]
    for order, booking in enumerate(queue_order(waiting), 1):
        route = [f for f in seats.values()
                 if f["origin_airport"] == booking["origin_airport"]
                 and f["destination_airport"] == booking["destination_airport"]]
        result = plan(booking, route, service_date, limit=OPTIONS_PER_BOOKING,
                      connection=seats.get(booking["onward_connection_flight_no"]))
        picked = choose(booking, result)
        base = {"order": order, "priority": priority(booking)[1],
                "cancellation_time": booking["cancellation_time"],
                "booking_id": booking["booking_id"],
                "lead_passenger_name": booking["lead_passenger_name"],
                "party_size": booking["party_size"],
                "route": f"{booking['origin_airport']}-{booking['destination_airport']}",
                "cancelled_flight_no": booking["cancelled_flight_no"],
                "earliest_acceptable_departure": booking["earliest_acceptable_departure"],
                "booking_note": result["booking_note"], "chosen_by": picked["chosen_by"],
                "model_reason": picked["reason"], "note_met": picked["note_met"]}
        option = picked["option"]
        if not option:
            rows.append({**base, "suggestion": f"NEEDS AGENT REVIEW ({result['status']})",
                         "agent_to_check": " ".join(result["reasons"] + picked["agent_checks"])})
            continue
        for part, leg in enumerate(option["flights"], 1):
            flight = seats[leg["flight_no"]]
            before = int(flight["open_seats_total"])
            left = before - leg["seats"]
            rows.append({**base, "suggestion": option["label"],
                         "part": f"{part} of {len(option['flights'])}",
                         "new_flight": leg["flight_no"], "departs": leg["departs"],
                         "seats_open_before": before, "seats_taken": leg["seats"],
                         "seats_left": left, "travellers": leg["travellers"],
                         "fare": option["fare"],
                         "agent_to_check": " ".join(option["warnings"] + picked["agent_checks"])})
            # Same rule as the database: assume the seats came out of the largest block.
            block = int(flight["open_seats_adjacent_max"])
            flight["open_seats_total"] = left
            flight["open_seats_adjacent_max"] = min(max(block - leg["seats"], 1), left)
    return rows


def main(argv):
    paths = [a for a in argv[1:] if not a.startswith("--")]
    flags = [a for a in argv[1:] if a.startswith("--")]
    if len(paths) != 1 or flags not in ([], ["--rules-only"]):
        sys.exit(__doc__)
    database = Supabase()
    done = {d["booking_id"] for d in database.everything("decisions") if d["action"] == "accepted"}
    bookings = database.everything("bookings")
    asked = []

    def ask_model(booking, result):
        asked.append(booking["booking_id"])
        if len(asked) % 20 == 0:
            print(f"asked the model about {len(asked)} bookings", flush=True)
        return recommend(booking, result)

    choose = rules_choice if flags else ask_model
    print("Choosing with", "the rules only" if flags else model_name(), flush=True)
    rows = allocate(bookings, database.everything("flights"), today(), done, choose)
    with open(paths[0], "w", newline="") as f:
        writer = csv.DictWriter(f, COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} rows written to {paths[0]}")


if __name__ == "__main__":
    try:
        main(sys.argv)
    except DatabaseError as error:
        sys.exit(f"Database error {error.status} {error.code}: {error.message}")
    except ModelError as error:
        sys.exit(f"Model error {error.status}: {error.message}")
