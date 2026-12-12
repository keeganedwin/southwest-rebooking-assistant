"""Which flights may be offered for a cancelled booking (REBOOKING_SPEC.md, Sections 3 to 5).

Usage: python3 flight_rules.py BOOKINGS.csv FLIGHTS.csv [PARTY_SIZE]
"""
import csv
import sys
from datetime import date, datetime
from itertools import combinations

# Allow-list, so a misspelled or unknown status is never offered by accident.
BOOKABLE_STATUSES = {"scheduled", "delayed"}
WINDOW_START = date(2026, 11, 18)
WINDOW_END = date(2026, 11, 23)
SPLIT_PARTY_SIZE, LARGE_GROUP, SMALL_GROUP = 4, 3, 1
LARGE_PARTY, MAX_FLIGHTS = 5, 4  # Parties this big may be spread over up to four flights.


def load_csv(path):
    """Return (complete_rows, incomplete_rows). Incomplete rows are never used."""
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    complete, incomplete = [], []
    for row in rows:
        # DictReader fills columns missing from a cut-off line with None.
        (incomplete if None in row.values() else complete).append(row)
    return complete, incomplete


def parse_time(text):
    """Real timestamps: '...T07:30' and '...T07:30:00' are the same moment."""
    return datetime.fromisoformat(text.strip())


def departure(flight):
    return parse_time(flight["departure_datetime"])


def exclusion_reason(flight, booking, seats_needed=None):
    """Why this flight must not be offered for this booking, or None if it may be.

    seats_needed defaults to the whole party; a split asks for fewer.
    """
    if seats_needed is None:
        seats_needed = int(booking["party_size"])
    route = ("origin_airport", "destination_airport")
    if any(flight[k] != booking[k] for k in route):
        return "different route"
    if flight["flight_status"].strip().lower() not in BOOKABLE_STATUSES:
        return "cancelled or unknown status"
    total = int(flight["open_seats_total"])
    if total == 0:
        return "no open seats"
    if total < seats_needed:
        return "fewer open seats than the party"
    if departure(flight) < parse_time(booking["earliest_acceptable_departure"]):
        return "departs before earliest acceptable departure"
    if not WINDOW_START <= departure(flight).date() <= WINDOW_END:
        return "outside 18 to 23 November"
    return None


def eligible_flights(booking, flights, seats_needed=None):
    """Flights that may be offered, earliest departure first."""
    ok = [f for f in flights if exclusion_reason(f, booking, seats_needed) is None]
    return sorted(ok, key=departure)


def seats_together(flight, booking):
    return int(flight["open_seats_adjacent_max"]) >= int(booking["party_size"])


def three_side_by_side(flight):
    return int(flight["open_seats_adjacent_max"]) >= LARGE_GROUP


def split_pairs(booking, flights):
    """(flight for 3, flight for 1) pairs, best first. Never the same flight twice."""
    pool = eligible_flights(booking, flights, seats_needed=SMALL_GROUP)

    def rank(pair):
        large, small = pair
        return (not three_side_by_side(large),                        # 3 side by side first
                abs(departure(large) - departure(small)),             # smallest gap (spec 5.4)
                max(departure(large), departure(small)))              # then whole party gone soonest

    candidates = sorted(
        ((large, small) for large in pool for small in pool
         if int(large["open_seats_total"]) >= LARGE_GROUP
         and large["flight_no"] != small["flight_no"]),
        key=rank)
    pairs, seen = [], set()
    for large, small in candidates:
        both = frozenset((large["flight_no"], small["flight_no"]))
        if both not in seen:  # A+B and B+A are one choice; keep the better one.
            seen.add(both)
            pairs.append((large, small))
    return pairs


def fewest_flights(booking, flights):
    """(flight, seats) legs for a large party that no single flight can take, or [].

    Uses as few flights as possible, then the smallest gap between departures.
    """
    size = int(booking["party_size"])
    pool = eligible_flights(booking, flights, seats_needed=1)
    pool = sorted({f["flight_no"]: f for f in pool}.values(), key=departure)

    def open_seats(flight):
        return int(flight["open_seats_total"])

    for count in range(2, MAX_FLIGHTS + 1):
        fits = [c for c in combinations(pool, count) if sum(map(open_seats, c)) >= size]
        if not fits:
            continue
        # Each combination keeps the pool's order, so it runs from earliest to latest.
        best = min(fits, key=lambda c: (departure(c[-1]) - departure(c[0]), departure(c[-1])))
        legs, remaining = [], size
        for i, flight in enumerate(sorted(best, key=open_seats, reverse=True)):
            seats = min(open_seats(flight), remaining - (count - i - 1))  # Leave 1 per later flight.
            legs.append((flight, seats))
            remaining -= seats
        return legs
    return []


def group_split(booking, flights, adults, children):
    """The suggestion for a large party, in the same shape as rebooking_options."""
    legs = fewest_flights(booking, flights)
    if not legs:
        return [], (f"No single flight and no split over up to {MAX_FLIGHTS} flights: "
                    "agent to review.")
    count = len(legs)
    if adults is None or children is None:
        note = (f"AGES NOT CONFIRMED. Confirm before offering: every flight with a minor needs "
                f"an adult, so this needs {count} adults if anyone is under 18.")
    elif children == 0:
        note = "Adults only."
    elif adults < count:
        return [], (f"No split: {count} flights need {count} adults. "
                    "Escalate to a supervisor.")
    else:
        note = "Every flight has an adult."
    return [{"label": f"SPLIT across {count} flights, agent to evaluate",
             "flights": legs, "note": note}], ""


def age_advice(adults, children):
    """Return (split_allowed, what the agent must know)."""
    if adults is None or children is None:
        return True, ("AGES NOT CONFIRMED. Confirm before offering: the single seat must go "
                      "to an adult (18+), and one adult with minors is never split.")
    if children == 0:
        return True, "Adults only: any 3 on the first flight, any 1 on the second."
    if adults < 2:
        return False, ("No split: a party with minors needs at least 2 adults to be split. "
                       "Offer one flight with room for everyone, or escalate to a supervisor.")
    return True, (f"Single seat: 1 adult. Group of 3: {adults - 1} adult(s) and "
                  f"{children} child(ren).")


def rebooking_options(booking, flights, adults=None, children=None, limit=3):
    """Return (options, message). Each option has a label, flights with seat counts, and a note.

    Ranking:
      1. One flight with seats for everyone, even if they are not side by side.
      2. A 3 + 1 split where the 3 sit side by side.
      3. Only if neither exists: the best other 3 + 1 split, flagged for the agent.
    No split is listed when one flight can seat the whole party side by side.
    A party of 5 or more that fits no flight gets one split over as few flights as possible.
    """
    size = int(booking["party_size"])
    if adults is not None and children is not None and adults + children != size:
        raise ValueError("adults + children must equal party_size")

    # Side by side first, then pairs, then flights where nobody can sit together.
    whole = sorted(eligible_flights(booking, flights),
                   key=lambda f: (not seats_together(f, booking),
                                  int(f["open_seats_adjacent_max"]) < 2,
                                  departure(f)))
    options = [single_option(f, booking, children) for f in whole[:limit]]

    if size >= LARGE_PARTY and not options:
        return group_split(booking, flights, adults, children)
    if size != SPLIT_PARTY_SIZE or any(seats_together(f, booking) for f in whole):
        return options, ""
    allowed, advice = age_advice(adults, children)
    if not allowed:
        return options, advice

    pairs = split_pairs(booking, flights)
    side_by_side = [p for p in pairs if three_side_by_side(p[0])][:limit]
    if side_by_side:
        options += [split_option("SPLIT 3 + 1, three side by side", p, advice)
                    for p in side_by_side]
    elif not options and pairs:
        options.append(split_option("SPLIT 3 + 1, NOT seated together", pairs[0], advice))
    elif not options:
        return options, "No single flight and no valid 3 + 1 pair: agent to review."
    return options, ""


def single_option(flight, booking, children):
    label, note = "ONE FLIGHT, seated together", ""
    if not seats_together(flight, booking):
        block = flight["open_seats_adjacent_max"]
        label = f"ONE FLIGHT, seats apart (largest block: {block})"
        if children != 0 and int(booking["party_size"]) > 1:
            note = "Check that every child can sit beside an adult."
    return {"label": label, "flights": [(flight, int(booking["party_size"]))], "note": note}


def split_option(label, pair, note):
    large, small = pair
    return {"label": label, "note": note,
            "flights": [(large, LARGE_GROUP), (small, SMALL_GROUP)]}


def describe(option):
    legs = " + ".join(f"{f['flight_no']} {f['departure_datetime']} ({seats})"
                      for f, seats in option["flights"])
    return f"{option['label']}: {legs}" + (f" | {option['note']}" if option["note"] else "")


def main(argv):
    bookings, bad_bookings = load_csv(argv[1])
    flights, bad_flights = load_csv(argv[2])
    for row in bad_bookings + bad_flights:
        print("SKIPPED incomplete row:", row.get("booking_id") or row.get("flight_no"), file=sys.stderr)
    if len(argv) > 3:
        bookings = [b for b in bookings if b["party_size"] == argv[3]]
    for booking in bookings:
        options, message = rebooking_options(booking, flights)
        print(booking["booking_id"])
        for option in options:
            print("  " + describe(option))
        if message or not options:
            print("  " + (message or "NO SINGLE FLIGHT: agent to review"))


if __name__ == "__main__":
    main(sys.argv)
