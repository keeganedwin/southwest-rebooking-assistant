"""Propose a rebooking for every booking at once. Books nothing.

Usage: python3 allocate.py OUTPUT.csv

Reads bookings and flights from Supabase and takes seats only in memory, so no seat is
proposed twice. Urgent booking notes are served first, then bookings in the order their
flights were cancelled.
The output names passengers: keep it out of the repository.
"""
import csv
import sys

from app import today
from db import DatabaseError, Supabase
from planner import plan, priority, queue_order

COLUMNS = ["order", "priority", "cancellation_time", "booking_id", "lead_passenger_name", "party_size", "route", "cancelled_flight_no",
           "earliest_acceptable_departure", "suggestion", "part", "new_flight", "departs",
           "seats_open_before", "seats_taken", "seats_left", "travellers", "fare",
           "booking_note", "agent_to_check"]


def allocate(bookings, flights, service_date, already_rebooked=()):
    """One row per booking per flight. The inputs are not changed."""
    seats = {f["flight_no"]: dict(f) for f in flights}
    rows = []
    waiting = [b for b in bookings if b["booking_id"] not in already_rebooked]
    for order, booking in enumerate(queue_order(waiting), 1):
        route = [f for f in seats.values()
                 if f["origin_airport"] == booking["origin_airport"]
                 and f["destination_airport"] == booking["destination_airport"]]
        result = plan(booking, route, service_date, limit=1,
                      connection=seats.get(booking["onward_connection_flight_no"]))
        base = {"order": order, "priority": priority(booking)[1],
                "cancellation_time": booking["cancellation_time"],
                "booking_id": booking["booking_id"],
                "lead_passenger_name": booking["lead_passenger_name"],
                "party_size": booking["party_size"],
                "route": f"{booking['origin_airport']}-{booking['destination_airport']}",
                "cancelled_flight_no": booking["cancelled_flight_no"],
                "earliest_acceptable_departure": booking["earliest_acceptable_departure"],
                "booking_note": result["booking_note"]}
        if not result["options"]:
            rows.append({**base, "suggestion": f"NEEDS AGENT REVIEW ({result['status']})",
                         "agent_to_check": " ".join(result["reasons"])})
            continue
        option = result["options"][0]
        for part, leg in enumerate(option["flights"], 1):
            flight = seats[leg["flight_no"]]
            before = int(flight["open_seats_total"])
            left = before - leg["seats"]
            rows.append({**base, "suggestion": option["label"],
                         "part": f"{part} of {len(option['flights'])}",
                         "new_flight": leg["flight_no"], "departs": leg["departs"],
                         "seats_open_before": before, "seats_taken": leg["seats"],
                         "seats_left": left, "travellers": leg["travellers"],
                         "fare": option["fare"], "agent_to_check": " ".join(option["warnings"])})
            # Same rule as the database: assume the seats came out of the largest block.
            block = int(flight["open_seats_adjacent_max"])
            flight["open_seats_total"] = left
            flight["open_seats_adjacent_max"] = min(max(block - leg["seats"], 1), left)
    return rows


def main(argv):
    if len(argv) != 2:
        sys.exit(__doc__)
    database = Supabase()
    done = {d["booking_id"] for d in database.everything("decisions") if d["action"] == "accepted"}
    rows = allocate(database.everything("bookings"), database.everything("flights"), today(), done)
    with open(argv[1], "w", newline="") as f:
        writer = csv.DictWriter(f, COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} rows written to {argv[1]}")


if __name__ == "__main__":
    try:
        main(sys.argv)
    except DatabaseError as error:
        sys.exit(f"Database error {error.status} {error.code}: {error.message}")
