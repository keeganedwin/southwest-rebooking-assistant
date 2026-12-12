"""Turns a booking and flights into what the agent sees (REBOOKING_SPEC.md)."""
from datetime import date

from flight_rules import WINDOW_END, exclusion_reason, parse_time, rebooking_options

AFFECTED_STATIONS = {"DEN", "MDW", "LAS", "PHX", "BWI", "HOU", "DAL",
                     "LAX", "OAK", "SAN", "STL", "MCO", "BNA", "SMF"}
CANCELLED_FROM, CANCELLED_TO = date(2026, 11, 15), date(2026, 11, 18)
LAST_REQUEST_DAY = date(2026, 11, 23)
CHECKS = ["travel dates", "same airports", "not cancelled", "not before earliest time", "open seats"]
# Booking notes that jump the queue, most urgent first (spec Section 4).
PRIORITY_NOTES = [("time critical", ("time critical", "funeral"))]


def priority(booking):
    """(rank, name): a lower rank is served first."""
    note = booking.get("agent_note", "").lower()
    for rank, (name, phrases) in enumerate(PRIORITY_NOTES):
        if any(phrase in note for phrase in phrases):
            return rank, name
    return len(PRIORITY_NOTES), ""


def queue_order(bookings):
    """Priority notes first, then by cancellation time."""
    return sorted(bookings, key=lambda b: (priority(b)[0], parse_time(b["cancellation_time"]),
                                           b["booking_id"]))


def scope_problems(booking, today):
    problems = []
    if not CANCELLED_FROM <= parse_time(booking["cancellation_time"]).date() <= CANCELLED_TO:
        problems.append("Original flight was not cancelled 15 to 18 Nov (clause 1.1).")
    if not AFFECTED_STATIONS & {booking["origin_airport"], booking["destination_airport"]}:
        problems.append("Neither airport is an affected station (clause 1.2).")
    if parse_time(booking["earliest_acceptable_departure"]).date() > WINDOW_END:
        problems.append("Requested departure is after 23 Nov, outside 18 to 23 Nov (clause 2.1).")
    if today > LAST_REQUEST_DAY:
        problems.append("Request made after 23 Nov (clauses 1.5 and 2.5).")
    return problems


def usable_connection(booking, connection):
    """The onward flight, if the flight data is good enough to check against it."""
    if (connection and connection["origin_airport"] == booking["destination_airport"]
            and connection["flight_status"] != "cancelled"):
        return connection
    return None


def connects(flight, connection):
    return (connection is None
            or parse_time(flight["arrival_datetime"]) < parse_time(connection["departure_datetime"]))


def fare_statement(booking, legs):
    if booking["waiver_eligible"]:
        return "No fare difference (clause 3.1)."
    difference = (sum(float(f["base_fare_usd"]) * seats for f, seats in legs)
                  - float(booking["fare_paid_usd"]))
    if difference > 0:
        return (f"Estimate: ${difference:.2f} more to collect. Agent to confirm "
                "(assumes fare_paid_usd is the total for the booking).")
    return "New fare is not higher. No refund is promised; agent decides."


def travellers(seats, adults, children):
    """Who goes on each flight of a suggestion (spec Section 5).

    Every flight gets an adult; children fill the other seats, largest group first.
    """
    known = adults is not None and children is not None
    if len(seats) == 1:
        if known:
            return [f"{adults} adult(s), {children} child(ren)"]
        return [f"all {seats[0]} (ages not confirmed)" if seats[0] > 1 else "1 traveller"]
    if not known:
        return ["1 traveller: must be an adult" if n == 1 else f"{n} travellers (ages not confirmed)"
                for n in seats]
    groups, waiting = [], children
    for n in seats:
        minors = min(waiting, n - 1)
        waiting -= minors
        grown = n - minors
        if minors:
            groups.append(f"{grown} adult(s), {minors} child(ren)")
        else:
            groups.append(f"{grown} adult" + ("s" if grown > 1 else ""))
    return groups


def warnings_for(booking, legs, label, connection_checked):
    notes = []
    onward = booking["onward_connection_flight_no"]
    if onward and not connection_checked:
        notes.append(f"Connection to {onward} NOT VERIFIED: its time is not in the flight data. "
                     "Check it before offering.")
    for flight, _ in legs:
        if flight["flight_status"] == "delayed":
            notes.append(f"{flight['flight_no']} is delayed.")
        if flight["weather_risk_flag"] in (True, "true"):
            notes.append(f"{flight['flight_no']} has a weather risk flag.")
    if booking["needs_wheelchair_assist"]:
        notes.append("Arrange wheelchair assistance.")
    if booking["travels_with_infant"]:
        notes.append("Party travels with an infant: confirm whether the infant needs a seat.")
    if label != "ONE FLIGHT, seated together" and int(booking["party_size"]) > 1:
        if "must sit together" in booking.get("agent_note", "").lower():
            notes.append("Booking note says the party must sit together: "
                         "this option does not guarantee it.")
        if "apart" in label or "NOT" in label or "SPLIT across" in label:
            notes.append("Seat moves: ask the floor lead.")
    return notes


def documentation_note(booking, legs):
    """The note the agent reviews before saving (clause 3.6)."""
    flights = ", ".join(f"{leg['flight_no']} ({leg['seats']} seat(s))" for leg in legs)
    note = f"Rebooked from {booking['cancelled_flight_no']} to {flights}."
    if booking["waiver_eligible"]:
        note = f"STORM WAIVER DEN NOV26 {booking['booking_id']}. " + note
    if len(legs) > 1:
        note += " Party split: record on every flight and cross-reference the other booking number(s)."
    return note


def plan(booking, flights, today, adults=None, children=None, limit=3, connection=None):
    """The answer for one booking. Raises ValueError if the head count is wrong."""
    note = booking.get("agent_note", "")
    problems = scope_problems(booking, today)
    if problems:
        return {"status": "OUT OF SCOPE: send to Revenue Management for manual review",
                "booking_note": note, "reasons": problems,
                "agent_to_do": ["Send to Revenue Management and tell the customer it is under review."],
                "options": []}

    connection = usable_connection(booking, connection)
    flights = [f for f in flights if connects(f, connection)]
    options, message = rebooking_options(booking, flights, adults, children, limit)
    checked = connection is not None
    verified = checked or not booking["onward_connection_flight_no"]
    shown = []
    for option in options:
        legs = option["flights"]
        who = travellers([seats for _, seats in legs], adults, children)
        detail = [{"flight_no": f["flight_no"], "seats": seats, "travellers": group,
                   "departs": f["departure_datetime"], "arrives": f["arrival_datetime"],
                   "open_seats": f["open_seats_total"],
                   "largest_block": f["open_seats_adjacent_max"]}
                  for (f, seats), group in zip(legs, who)]
        shown.append({
            "label": option["label"],
            "flights": detail,
            "fare": fare_statement(booking, legs),
            "note_to_record": documentation_note(booking, detail),
            "checks_passed": CHECKS + (["onward connection"] if verified else []),
            "warnings": ([option["note"]] if option["note"] else [])
                        + warnings_for(booking, legs, option["label"], checked),
        })

    reasons = [message] if message else []
    if children and adults == 0:
        reasons.append("Party of only minors: never split. Escalate to a supervisor.")
    if not shown and not message:
        reasons.append("No single flight has enough seats: agent to review.")
    if not shown and children and adults == 1:
        reasons.append("One adult with minors and no single flight: escalate to a supervisor.")

    to_do = []
    if (adults is None or children is None) and int(booking["party_size"]) > 1:
        to_do.append("Confirm ages: how many are adults (18+) and how many are under 18.")
    to_do.append("Choose the flight(s), get the customer's yes, then accept, edit or reject."
                 if shown else "Review this booking manually.")
    return {"status": "OPTIONS" if shown else "NO OPTIONS", "booking_note": note,
            "reasons": reasons, "agent_to_do": to_do, "options": shown}


def edit_problem(booking, flights, legs, today, adults=None, children=None, connection=None):
    """Why an agent's own arrangement breaks the rules, or None (spec Sections 3 and 5)."""
    problems = scope_problems(booking, today)
    if problems:
        return " ".join(problems)
    size = int(booking["party_size"])
    numbers = [leg["flight_no"] for leg in legs]
    if len(set(numbers)) != len(numbers):
        return "List each flight once."
    if sum(leg["seats"] for leg in legs) != size:
        return f"Seats must add up to the party of {size}."
    if adults is not None and children is not None and adults + children != size:
        return "adults + children must equal party_size."
    if len(legs) > 1:
        if adults is None or children is None:
            return "Confirm ages before splitting."
        if children and (adults < 2 or len(legs) > adults):
            return ("Every flight with a minor needs an adult from the party; "
                    "one adult with minors is never split.")
    by_number = {f["flight_no"]: f for f in flights}
    connection = usable_connection(booking, connection)
    for leg in legs:
        flight = by_number.get(leg["flight_no"])
        if not flight:
            return f"{leg['flight_no']} does not fly this route."
        reason = exclusion_reason(flight, booking, leg["seats"])
        if reason:
            return f"{leg['flight_no']}: {reason}."
        if not connects(flight, connection):
            return f"{leg['flight_no']} arrives too late for the onward connection."
    return None
