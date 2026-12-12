"""API tests with a stand-in database. Run: .venv/bin/python -m unittest discover -s service"""
import unittest
from datetime import date
from unittest import mock

try:
    from fastapi.testclient import TestClient

    import app as service
    from db import DatabaseError
except ImportError:  # The rule tests still run without FastAPI installed.
    TestClient = None


def booking(**changes):
    row = {"booking_id": "TEST-1", "party_size": 4, "cancelled_flight_no": "WN3000",
           "origin_airport": "DEN", "destination_airport": "MDW",
           "cancellation_time": "2026-11-16T04:00:00",
           "earliest_acceptable_departure": "2026-11-18T06:00:00",
           "waiver_eligible": True, "fare_paid_usd": 800.0, "onward_connection_flight_no": "",
           "needs_wheelchair_assist": False, "travels_with_infant": False}
    return {**row, **changes}


def flight(number, departs, total, block, fare=200.0, status="scheduled"):
    return {"flight_no": number, "origin_airport": "DEN", "destination_airport": "MDW",
            "departure_datetime": departs, "arrival_datetime": departs,
            "open_seats_total": total, "open_seats_adjacent_max": block,
            "base_fare_usd": fare, "flight_status": status, "weather_risk_flag": False}


class FakeDatabase:
    def __init__(self, record, flights):
        self.record, self.rows = record, flights
        self.accepted_row, self.rejections, self.failure = None, [], None
        self.onward = None

    def booking(self, booking_id):
        return self.record if booking_id == self.record["booking_id"] else None

    def flights(self, origin, destination):
        return self.rows

    def flight(self, flight_no):
        return next((f for f in self.rows + [self.onward] if f and f["flight_no"] == flight_no), None)

    def set_reason(self, decision_id, reason):
        self.accepted_row["reason"] = reason

    def accepted(self, booking_id):
        return self.accepted_row

    def accept(self, booking_id, legs, agent, note):
        if self.failure:
            raise self.failure
        self.accepted_row = {"legs": legs, "agent": agent, "note": note}
        return 1

    def reject(self, booking_id, legs, agent, reason):
        self.rejections.append(reason)


SPLIT = [{"flight_no": "A3", "seats": 3}, {"flight_no": "A1", "seats": 1}]


@unittest.skipIf(TestClient is None, "FastAPI is not installed")
class Api(unittest.TestCase):
    def setUp(self):
        self.database = FakeDatabase(booking(), [flight("A3", "2026-11-19T07:00:00", 3, 3),
                                                 flight("A1", "2026-11-19T09:00:00", 1, 1)])
        service.app.dependency_overrides[service.get_database] = lambda: self.database
        patch = mock.patch.object(service, "today", lambda: date(2026, 11, 18))
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(service.app.dependency_overrides.clear)
        self.client = TestClient(service.app)

    def accept(self, **changes):
        body = {"agent": "Test Agent", "flights": SPLIT, "customer_confirmed": True,
                "adults": 2, "children": 2, **changes}
        return self.client.post("/bookings/TEST-1/accept", json=body)

    def options(self):
        return self.client.get("/bookings/TEST-1/options").json()

    def test_options_show_the_split_and_change_nothing(self):
        result = self.options()
        self.assertEqual(result["options"][0]["label"], "SPLIT 3 + 1, three side by side")
        self.assertIn("No fare difference", result["options"][0]["fare"])
        self.assertIsNone(self.database.accepted_row)

    def test_agent_accepts_with_customer_yes(self):
        response = self.accept()
        self.assertEqual(response.status_code, 200)
        self.assertIn("STORM WAIVER DEN NOV26 TEST-1", response.json()["documentation_note"])
        self.assertEqual(self.options()["status"], "ALREADY REBOOKED")
        self.assertEqual(self.accept().status_code, 409)

    def test_no_customer_yes_no_booking(self):
        self.assertEqual(self.accept(customer_confirmed=False).status_code, 422)
        self.assertIsNone(self.database.accepted_row)

    def test_split_needs_confirmed_ages(self):
        self.assertEqual(self.accept(adults=None, children=None).status_code, 422)

    def test_one_adult_with_children_cannot_be_split(self):
        self.assertEqual(self.accept(adults=1, children=3).status_code, 409)

    def test_flight_that_was_never_offered_is_refused(self):
        response = self.accept(flights=[{"flight_no": "ZZ9", "seats": 4}])
        self.assertEqual(response.status_code, 409)

    def test_seats_taken_in_the_meantime(self):
        self.database.failure = DatabaseError(400, "P0001", "seats_gone A3")
        self.assertEqual(self.accept().status_code, 409)

    def test_rejection_is_recorded_with_a_reason(self):
        response = self.client.post("/bookings/TEST-1/reject", json={
            "agent": "Test Agent", "flights": SPLIT, "reason": "Customer wants to wait"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.database.rejections, ["Customer wants to wait"])

    def test_late_request_is_out_of_scope(self):
        with mock.patch.object(service, "today", lambda: date(2026, 11, 24)):
            result = self.options()
        self.assertTrue(result["status"].startswith("OUT OF SCOPE"))
        self.assertEqual(result["options"], [])

    def test_not_eligible_shows_an_estimate(self):
        self.database.record = booking(waiver_eligible=False, fare_paid_usd=500.0)
        self.assertIn("$300.00", self.options()["options"][0]["fare"])

    def test_recommend_asks_the_model_and_books_nothing(self):
        reply = '{"option_id": "A", "reason": "Only choice.", "note_met": null, "agent_checks": []}'
        service.app.dependency_overrides[service.get_model] = lambda: lambda system, user: reply
        result = self.client.post("/bookings/TEST-1/recommend").json()
        self.assertEqual(result["status"], "RECOMMENDED")
        self.assertEqual([f["flight_no"] for f in result["recommendation"]["flights"]], ["A3", "A1"])
        self.assertEqual(result["reason"], "Only choice.")
        self.assertIsNone(self.database.accepted_row)

    def test_unknown_booking(self):
        self.assertEqual(self.client.get("/bookings/NOPE/options").status_code, 404)

    # Split: no flight has 4 seats, two flights cover 3 and 1.
    def split_for(self, adults, children):
        return self.client.get(f"/bookings/TEST-1/options?adults={adults}&children={children}").json()

    def test_split_for_adults_only(self):
        legs = self.split_for(4, 0)["options"][0]["flights"]
        self.assertEqual([(f["flight_no"], f["seats"], f["travellers"]) for f in legs],
                         [("A3", 3, "3 adults"), ("A1", 1, "1 adult")])

    def test_split_for_adults_and_children(self):
        legs = self.split_for(2, 2)["options"][0]["flights"]
        self.assertEqual([f["travellers"] for f in legs], ["1 adult(s), 2 child(ren)", "1 adult"])
        self.assertEqual(len({f["flight_no"] for f in legs}), 2)

    def test_one_flight_cannot_be_used_for_both_groups(self):
        self.database.rows = [flight("A3", "2026-11-19T07:00:00", 3, 3)]
        self.assertEqual(self.split_for(4, 0)["options"], [])
        response = self.accept(flights=[{"flight_no": "A3", "seats": 3}, {"flight_no": "A3", "seats": 1}],
                               edit=True, reason="test", adults=4, children=0)
        self.assertEqual(response.status_code, 409)

    def test_one_adult_is_told_to_escalate(self):
        result = self.split_for(1, 3)
        self.assertEqual(result["options"], [])
        self.assertIn("supervisor", " ".join(result["reasons"]))

    def test_minors_only_are_told_to_escalate(self):
        self.assertIn("only minors", " ".join(self.split_for(0, 4)["reasons"]))

    # Time limit, with real DEN-MDW flight times (BKG-10020: earliest 19 Nov 07:00).
    def test_only_the_flight_after_the_limit_is_offered(self):
        self.database.record = booking(party_size=3, earliest_acceptable_departure="2026-11-19T07:00:00")
        self.database.rows = [flight("WN1042", "2026-11-19T06:15:00", 3, 2),
                              flight("WN1055", "2026-11-19T13:05:00", 4, 2)]
        offered = [f["flight_no"] for o in self.options()["options"] for f in o["flights"]]
        self.assertEqual(offered, ["WN1055"])

    def test_departure_after_23_november_is_flagged(self):
        self.database.record = booking(earliest_acceptable_departure="2026-11-24T06:00:00")
        result = self.options()
        self.assertTrue(result["status"].startswith("OUT OF SCOPE"))
        self.assertIn("clause 2.1", " ".join(result["reasons"]))

    def test_flight_arriving_after_the_onward_flight_is_not_suggested(self):
        self.database.record = booking(party_size=1, onward_connection_flight_no="ON1")
        self.database.onward = {**flight("ON1", "2026-11-19T08:00:00", 1, 1), "origin_airport": "MDW"}
        option = self.options()["options"]
        self.assertEqual([o["flights"][0]["flight_no"] for o in option], ["A3"])
        self.assertIn("onward connection", option[0]["checks_passed"])

    def test_unknown_onward_flight_is_flagged_not_verified(self):
        self.database.record = booking(onward_connection_flight_no="WN3101")
        option = self.options()["options"][0]
        self.assertIn("NOT VERIFIED", " ".join(option["warnings"]))
        self.assertNotIn("onward connection", option["checks_passed"])

    def test_booking_note_is_shown_and_a_conflict_is_warned(self):
        self.database.record = booking(agent_note="Party of 4 must sit together.")
        result = self.options()
        self.assertEqual(result["booking_note"], "Party of 4 must sit together.")
        self.assertIn("must sit together", " ".join(result["options"][0]["warnings"]))

    def test_draft_note_is_shown_before_accepting(self):
        self.assertIn("STORM WAIVER DEN NOV26 TEST-1", self.options()["options"][0]["note_to_record"])

    def test_edited_note_must_keep_the_waiver_line(self):
        self.assertEqual(self.accept(note="Moved them.").status_code, 422)

    def test_agent_edit_needs_a_reason_and_follows_the_rules(self):
        self.database.rows = [flight("B1", "2026-11-19T07:00:00", 2, 2),
                              flight("B2", "2026-11-19T09:00:00", 2, 2)]
        two_and_two = [{"flight_no": "B1", "seats": 2}, {"flight_no": "B2", "seats": 2}]
        self.assertEqual(self.accept(flights=two_and_two).status_code, 409)
        self.assertEqual(self.accept(flights=two_and_two, edit=True).status_code, 422)
        self.assertEqual(self.accept(flights=two_and_two, edit=True, reason="Customer asked",
                                     adults=1, children=3).status_code, 409)
        self.assertEqual(self.accept(flights=two_and_two, edit=True,
                                     reason="Customer asked").status_code, 200)
        self.assertEqual(self.database.accepted_row["reason"], "Customer asked")

    def test_refused_split_says_to_escalate(self):
        response = self.client.post("/bookings/TEST-1/reject", json={
            "agent": "Test Agent", "flights": SPLIT, "reason": "Will not split"})
        self.assertIn("supervisor", response.json()["next"])


@unittest.skipIf(TestClient is None, "FastAPI is not installed")
class LargeParty(unittest.TestCase):
    """A party of 6 with 4 + 1 + 1 + 1 open seats, like BKG-10126."""

    def setUp(self):
        self.database = FakeDatabase(booking(party_size=6), [
            flight("F4", "2026-11-19T10:00:00", 4, 2), flight("F1A", "2026-11-19T12:00:00", 1, 1),
            flight("F1B", "2026-11-19T14:00:00", 1, 1), flight("F1C", "2026-11-21T08:00:00", 1, 1)])
        service.app.dependency_overrides[service.get_database] = lambda: self.database
        patch = mock.patch.object(service, "today", lambda: date(2026, 11, 18))
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(service.app.dependency_overrides.clear)
        self.client = TestClient(service.app)

    def options(self, query=""):
        return self.client.get(f"/bookings/TEST-1/options{query}").json()

    def test_uses_as_few_flights_as_possible_and_changes_nothing(self):
        option = self.options()["options"][0]
        self.assertEqual(option["label"], "SPLIT across 3 flights, agent to evaluate")
        self.assertEqual([(f["flight_no"], f["seats"]) for f in option["flights"]],
                         [("F4", 4), ("F1A", 1), ("F1B", 1)])
        self.assertIn("AGES NOT CONFIRMED", option["warnings"][0])
        self.assertIsNone(self.database.accepted_row)

    def test_every_flight_gets_an_adult(self):
        legs = self.options("?adults=3&children=3")["options"][0]["flights"]
        self.assertEqual([f["travellers"] for f in legs],
                         ["1 adult(s), 3 child(ren)", "1 adult", "1 adult"])

    def test_too_few_adults_means_no_split(self):
        result = self.options("?adults=2&children=4")
        self.assertEqual(result["options"], [])
        self.assertIn("supervisor", " ".join(result["reasons"]))

    def test_four_flights_are_used_when_needed(self):
        self.database.rows[0] = flight("F3", "2026-11-19T10:00:00", 3, 3)
        legs = self.options()["options"][0]["flights"]
        self.assertEqual([f["seats"] for f in legs], [3, 1, 1, 1])

    def test_agent_can_accept_it_after_confirming_ages(self):
        flights = [{"flight_no": "F4", "seats": 4}, {"flight_no": "F1A", "seats": 1},
                   {"flight_no": "F1B", "seats": 1}]
        body = {"agent": "Test Agent", "flights": flights, "customer_confirmed": True}
        url = "/bookings/TEST-1/accept"
        self.assertEqual(self.client.post(url, json=body).status_code, 422)
        response = self.client.post(url, json={**body, "adults": 6, "children": 0})
        self.assertEqual(response.status_code, 200)


@unittest.skipIf(TestClient is None, "FastAPI is not installed")
class Allocation(unittest.TestCase):
    def test_urgent_notes_jump_the_line(self):
        from planner import queue_order

        def record(number, hour, note=""):
            return booking(booking_id=number, agent_note=note,
                           cancellation_time=f"2026-11-16T{hour:02}:00:00")

        queue = queue_order([record("LATE-FUNERAL", 12, "Funeral, time critical."),
                             record("SECOND", 5, "Party of 4 must sit together."),
                             record("GATE", 11, "At the gate now."), record("FIRST", 4)])
        self.assertEqual([b["booking_id"] for b in queue],
                         ["LATE-FUNERAL", "FIRST", "SECOND", "GATE"])

    def test_no_seat_is_given_out_twice(self):
        from allocate import allocate

        common = {"lead_passenger_name": "Test", "party_size": 2, "agent_note": ""}
        records = [booking(booking_id="TEST-2", cancellation_time="2026-11-16T05:00:00", **common),
                   booking(booking_id="TEST-1", cancellation_time="2026-11-16T04:00:00", **common),
                   booking(booking_id="TEST-3", cancellation_time="2026-11-16T06:00:00", **common)]
        flights = [flight("A3", "2026-11-19T07:00:00", 3, 3),
                   flight("A2", "2026-11-19T09:00:00", 2, 2)]
        rows = allocate(records, flights, date(2026, 11, 18))
        self.assertEqual([(r["booking_id"], r.get("new_flight"), r.get("seats_left")) for r in rows],
                         [("TEST-1", "A3", 1), ("TEST-2", "A2", 0), ("TEST-3", None, None)])
        self.assertIn("NEEDS AGENT REVIEW", rows[2]["suggestion"])
        self.assertEqual(flights[0]["open_seats_total"], 3, "inputs must not change")


if __name__ == "__main__":
    unittest.main()
