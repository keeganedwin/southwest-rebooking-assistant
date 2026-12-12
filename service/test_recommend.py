"""The model step, with a stand-in model: no network and no cost."""
import json
import unittest

import llm
from planner import plan
from recommend import PROMPT_FILE, candidates, recommend
from datetime import date


def booking(**changes):
    row = {"booking_id": "TEST-1", "lead_passenger_name": "Z. Private", "party_size": 4,
           "cancelled_flight_no": "WN3000", "origin_airport": "DEN", "destination_airport": "MDW",
           "cancellation_time": "2026-11-16T04:00:00",
           "earliest_acceptable_departure": "2026-11-18T06:00:00",
           "waiver_eligible": True, "fare_paid_usd": 800.0, "onward_connection_flight_no": "",
           "needs_wheelchair_assist": False, "travels_with_infant": False,
           "agent_note": "Land before 9pm local."}
    return {**row, **changes}


def flight(number, departs, total, block):
    return {"flight_no": number, "origin_airport": "DEN", "destination_airport": "MDW",
            "departure_datetime": departs, "arrival_datetime": departs,
            "open_seats_total": total, "open_seats_adjacent_max": block,
            "base_fare_usd": 200.0, "flight_status": "scheduled", "weather_risk_flag": False}


FLIGHTS = [flight("EARLY", "2026-11-19T07:00:00", 6, 2), flight("LATER", "2026-11-20T07:00:00", 6, 2),
           flight("THREE", "2026-11-19T09:00:00", 3, 3)]


def planned(record=None, flights=FLIGHTS):
    return plan(record or booking(), flights, date(2026, 11, 18), limit=8)


def answer(option_id, **extra):
    return json.dumps({"option_id": option_id, "reason": "Because.", "note_met": True,
                       "agent_checks": ["Check seats"], **extra})


class Model:
    """Replies in turn and remembers what it was sent."""

    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []

    def __call__(self, system, user):
        self.sent.append((system, user))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def chosen(picked):
    return [f["flight_no"] for f in picked["option"]["flights"]]


class Recommend(unittest.TestCase):
    def test_the_model_picks_one_of_the_allowed_options(self):
        model = Model(answer("B"))
        picked = recommend(booking(), planned(), model)
        self.assertEqual(chosen(picked), ["LATER"])
        self.assertEqual(picked["reason"], "Because.")
        self.assertEqual(len(model.sent), 1)

    def test_prompt_file_note_and_weekday_are_sent_but_no_passenger_name(self):
        model = Model(answer("A"))
        recommend(booking(), planned(), model)
        system, user = model.sent[0]
        self.assertEqual(system, PROMPT_FILE.read_text())
        self.assertIn("Land before 9pm local.", user)
        self.assertIn("Thursday", user)
        self.assertNotIn("Private", user)

    def test_a_split_is_not_offered_while_one_flight_can_take_everyone(self):
        labels = [o["label"] for o in candidates(planned()).values()]
        self.assertTrue(labels and all(label.startswith("ONE FLIGHT") for label in labels))

    def test_an_invented_flight_is_refused_and_asked_again(self):
        model = Model(answer("Z"), "Sure! " + answer("A"))
        picked = recommend(booking(), planned(), model)
        self.assertEqual(chosen(picked), ["EARLY"])
        self.assertIn("rejected", model.sent[1][1])

    def test_two_bad_answers_fall_back_to_the_rules_and_say_so(self):
        picked = recommend(booking(), planned(), Model("no idea", answer("Z")))
        self.assertEqual(chosen(picked), ["EARLY"])
        self.assertEqual(picked["chosen_by"], "rules (model answer rejected)")

    def test_the_model_may_send_a_booking_to_the_agent(self):
        picked = recommend(booking(), planned(), Model(answer(None)))
        self.assertIsNone(picked["option"])

    def test_it_is_asked_even_when_nothing_is_allowed(self):
        model = Model(answer(None))
        picked = recommend(booking(), planned(flights=[]), model)
        self.assertIsNone(picked["option"])
        self.assertEqual(len(model.sent), 1)

    def test_an_outage_falls_back_to_the_rules(self):
        picked = recommend(booking(), planned(), Model(llm.ModelError(503, "busy")))
        self.assertEqual(picked["chosen_by"], "rules (model unavailable)")

    def test_no_credit_stops_the_run(self):
        with self.assertRaises(llm.ModelError):
            recommend(booking(), planned(), Model(llm.ModelError(402, "no credit")))


if __name__ == "__main__":
    unittest.main()
