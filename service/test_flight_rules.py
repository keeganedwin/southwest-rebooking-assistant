"""Run from the project root: python3 -m unittest discover -s service -v

Flight rows are copied unchanged from the seat availability file.
"""
import os
import tempfile
import unittest

from flight_rules import (eligible_flights, exclusion_reason, load_csv, rebooking_options,
                          split_pairs)

HEADER = ("flight_no,origin_airport,destination_airport,departure_datetime,arrival_datetime,"
          "aircraft_type,open_seats_total,open_seats_adjacent_max,fare_class_open,"
          "base_fare_usd,flight_status,weather_risk_flag")


def flight(line):
    return dict(zip(HEADER.split(","), line.split(",")))


def booking(party_size, origin, destination, earliest):
    return {"party_size": str(party_size), "origin_airport": origin,
            "destination_airport": destination, "earliest_acceptable_departure": earliest}


WN1003 = flight("WN1003,DEN,LAS,2026-11-18T06:30,2026-11-18T07:35,737-700,0,0,Anytime,254.00,scheduled,false")
WN1004 = flight("WN1004,DEN,PHX,2026-11-18T06:45,2026-11-18T08:40,737-800,2,2,Anytime,276.50,scheduled,true")
WN1025 = flight("WN1025,DEN,SMF,2026-11-18T16:50,2026-11-18T18:25,737-700,3,1,Anytime,264.00,cancelled,true")
WN1032 = flight("WN1032,LAS,DEN,2026-11-18T07:30,2026-11-18T10:25,737-800,2,2,Anytime,269.00,scheduled,false")
WN1042 = flight("WN1042,DEN,MDW,2026-11-19T06:15,2026-11-19T09:30,737-800,3,2,Anytime,296.00,delayed,true")
WN1055 = flight("WN1055,DEN,MDW,2026-11-19T13:05,2026-11-19T16:20,737-700,4,2,Wanna Get Away Plus,232.00,scheduled,false")

BKG_10007 = booking(1, "LAS", "DEN", "2026-11-18T07:30:00")
BKG_10020 = booking(3, "DEN", "MDW", "2026-11-19T07:00:00")


class TimeLimit(unittest.TestCase):
    def test_flight_just_before_the_limit_is_rejected(self):
        # Departs 06:15, limit 07:00.
        self.assertEqual(exclusion_reason(WN1042, BKG_10020),
                         "departs before earliest acceptable departure")

    def test_flight_just_after_the_limit_is_offered(self):
        # Departs 13:05, limit 07:00.
        self.assertIsNone(exclusion_reason(WN1055, BKG_10020))

    def test_flight_exactly_at_the_limit_is_offered(self):
        # Comparing the raw text would wrongly reject this flight.
        self.assertLess(WN1032["departure_datetime"], BKG_10007["earliest_acceptable_departure"])
        self.assertIsNone(exclusion_reason(WN1032, BKG_10007))

    def test_only_the_later_flight_is_returned(self):
        self.assertEqual(eligible_flights(BKG_10020, [WN1055, WN1042]), [WN1055])


class StatusAndSeats(unittest.TestCase):
    def test_cancelled_flight_with_open_seats_is_rejected(self):
        b = booking(1, "DEN", "SMF", "2026-11-18T06:00:00")
        self.assertEqual(exclusion_reason(WN1025, b), "cancelled or unknown status")

    def test_full_flight_is_rejected(self):
        b = booking(1, "DEN", "LAS", "2026-11-18T06:00:00")
        self.assertEqual(exclusion_reason(WN1003, b), "no open seats")

    def test_two_seats_are_not_offered_to_a_party_of_four(self):
        b = booking(4, "DEN", "PHX", "2026-11-18T06:00:00")
        self.assertEqual(exclusion_reason(WN1004, b), "fewer open seats than the party")

    def test_two_seats_are_offered_to_a_party_of_two(self):
        b = booking(2, "DEN", "PHX", "2026-11-18T06:00:00")
        self.assertIsNone(exclusion_reason(WN1004, b))


WN1002 = flight("WN1002,DEN,MDW,2026-11-18T06:15,2026-11-18T09:30,737 MAX 8,1,1,Business Select,412.00,delayed,true")
WN1082 = flight("WN1082,DEN,MDW,2026-11-20T06:15,2026-11-20T09:30,737 MAX 8,7,2,Wanna Get Away Plus,219.00,scheduled,true")
WN1136 = flight("WN1136,DEN,PHX,2026-11-21T13:25,2026-11-21T15:20,737 MAX 8,4,4,Wanna Get Away Plus,197.00,scheduled,false")
WN1028 = flight("WN1028,DEN,PHX,2026-11-18T18:20,2026-11-18T20:15,737-700,7,3,Wanna Get Away,158.00,scheduled,false")

WN1020 = flight("WN1020,DEN,HOU,2026-11-18T14:50,2026-11-18T18:15,737-800,6,2,Wanna Get Away,187.00,scheduled,false")
WN1046 = flight("WN1046,DEN,HOU,2026-11-19T07:20,2026-11-19T10:45,737 MAX 8,3,3,Anytime,288.00,scheduled,false")
WN1100 = flight("WN1100,DEN,HOU,2026-11-20T14:50,2026-11-20T18:15,737 MAX 8,1,1,Business Select,421.00,scheduled,false")
WN1048 = flight("WN1048,DEN,LAX,2026-11-19T07:50,2026-11-19T09:20,737-800,4,1,Wanna Get Away Plus,241.00,scheduled,false")
WN1097 = flight("WN1097,DEN,LAX,2026-11-20T13:45,2026-11-20T15:15,737 MAX 8,4,2,Wanna Get Away Plus,233.00,scheduled,false")

# Neither MDW flight below has 4 seats: WN1042 has 3, WN1002 has 1.
FAMILY_MDW = booking(4, "DEN", "MDW", "2026-11-18T06:00:00")


def splits(result):
    return [o for o in result[0] if o["label"].startswith("SPLIT")]


def legs(option):
    return [(f["flight_no"], seats) for f, seats in option["flights"]]


class SplitThreeAndOne(unittest.TestCase):
    def test_adults_only_are_split_three_and_one_and_labelled(self):
        options, _ = rebooking_options(FAMILY_MDW, [WN1002, WN1042], adults=4, children=0)
        # WN1042 has only 2 side by side, so this is the flagged last resort.
        self.assertEqual([o["label"] for o in options], ["SPLIT 3 + 1, NOT seated together"])
        self.assertEqual(legs(options[0]), [("WN1042", 3), ("WN1002", 1)])
        self.assertIn("Adults only", options[0]["note"])

    def test_two_adults_two_children_puts_an_adult_in_the_single_seat(self):
        option = splits(rebooking_options(FAMILY_MDW, [WN1002, WN1042], adults=2, children=2))[0]
        self.assertIn("Single seat: 1 adult", option["note"])
        self.assertIn("1 adult(s) and 2 child(ren)", option["note"])

    def test_three_adults_one_child_can_split(self):
        option = splits(rebooking_options(FAMILY_MDW, [WN1002, WN1042], adults=3, children=1))[0]
        self.assertIn("2 adult(s) and 1 child(ren)", option["note"])

    def test_one_adult_with_children_is_never_split(self):
        options, message = rebooking_options(FAMILY_MDW, [WN1002, WN1042], adults=1, children=3)
        self.assertEqual(options, [])
        self.assertIn("No split", message)

    def test_unknown_ages_are_flagged(self):
        option = splits(rebooking_options(FAMILY_MDW, [WN1002, WN1042]))[0]
        self.assertIn("AGES NOT CONFIRMED", option["note"])

    def test_wrong_head_count_is_refused(self):
        with self.assertRaises(ValueError):
            rebooking_options(FAMILY_MDW, [WN1002, WN1042], adults=2, children=1)


class SameSeatsNeverUsedTwice(unittest.TestCase):
    def test_one_flight_cannot_supply_both_groups(self):
        options, message = rebooking_options(FAMILY_MDW, [WN1042], adults=4, children=0)
        self.assertEqual(options, [])
        self.assertIn("agent to review", message)

    def test_a_repeated_row_is_not_a_second_flight(self):
        options, _ = rebooking_options(FAMILY_MDW, [WN1042, dict(WN1042)], adults=4, children=0)
        self.assertEqual(options, [])

    def test_each_split_uses_two_different_flights_once(self):
        found = split_pairs(FAMILY_MDW, [WN1002, WN1042, WN1055, WN1082])
        used = [frozenset(f["flight_no"] for f in pair) for pair in found]
        self.assertTrue(all(len(pair) == 2 for pair in used))
        self.assertEqual(len(used), len(set(used)))


class Ranking(unittest.TestCase):
    HOU = booking(4, "DEN", "HOU", "2026-11-18T06:00:00")

    def test_one_flight_in_pairs_ranks_above_a_side_by_side_split(self):
        options, _ = rebooking_options(self.HOU, [WN1100, WN1046, WN1020], adults=4, children=0)
        self.assertEqual([o["label"] for o in options],
                         ["ONE FLIGHT, seats apart (largest block: 2)",
                          "SPLIT 3 + 1, three side by side",
                          "SPLIT 3 + 1, three side by side"])
        self.assertEqual(legs(options[0]), [("WN1020", 4)])
        self.assertEqual([legs(o) for o in options[1:]],
                         [[("WN1046", 3), ("WN1020", 1)], [("WN1046", 3), ("WN1100", 1)]])

    def test_side_by_side_split_is_offered_when_no_flight_takes_all_four(self):
        options, _ = rebooking_options(self.HOU, [WN1100, WN1046], adults=4, children=0)
        self.assertEqual([o["label"] for o in options], ["SPLIT 3 + 1, three side by side"])

    def test_not_together_split_is_hidden_when_something_better_exists(self):
        options, _ = rebooking_options(FAMILY_MDW, [WN1002, WN1042, WN1055])
        self.assertEqual([o["label"] for o in options],
                         ["ONE FLIGHT, seats apart (largest block: 2)"])

    def test_not_together_split_is_shown_once_as_the_last_resort(self):
        second_single = dict(WN1002, flight_no="TEST1")
        options, _ = rebooking_options(FAMILY_MDW, [WN1002, second_single, WN1042])
        self.assertEqual([o["label"] for o in options], ["SPLIT 3 + 1, NOT seated together"])

    def test_pairs_rank_above_a_flight_with_no_two_seats_together(self):
        family = booking(4, "DEN", "LAX", "2026-11-18T06:00:00")
        options, _ = rebooking_options(family, [WN1048, WN1097])
        self.assertEqual([legs(o)[0][0] for o in options], ["WN1097", "WN1048"])

    def test_four_together_comes_first_and_means_no_split(self):
        family = booking(4, "DEN", "PHX", "2026-11-18T08:30:00")
        options, _ = rebooking_options(family, [WN1004, WN1028, WN1136], adults=4, children=0)
        self.assertEqual(legs(options[0]), [("WN1136", 4)])
        self.assertEqual(options[0]["label"], "ONE FLIGHT, seated together")
        self.assertFalse(splits((options, "")))

    def test_split_with_the_smallest_gap_comes_first(self):
        # Spec 5.4: two flights as close together as possible, even if they leave later.
        early = dict(WN1046, flight_no="EARLY3", departure_datetime="2026-11-18T07:00")
        far = dict(WN1100, flight_no="FAR1", departure_datetime="2026-11-19T07:00")
        late = dict(WN1046, flight_no="LATE3", departure_datetime="2026-11-20T07:00")
        near = dict(WN1100, flight_no="NEAR1", departure_datetime="2026-11-20T08:00")
        first = split_pairs(self.HOU, [early, far, late, near])[0]
        self.assertEqual([f["flight_no"] for f in first], ["LATE3", "NEAR1"])

    def test_cancelled_flight_is_never_part_of_a_split(self):
        family = booking(4, "DEN", "SMF", "2026-11-18T06:00:00")
        one_seat = dict(WN1025, flight_no="TEST1", open_seats_total="1", flight_status="scheduled")
        self.assertEqual(rebooking_options(family, [WN1025, one_seat])[0], [])


class SplitNotSideBySide(unittest.TestCase):
    # Real MCO flights: 3 and 2 open seats, but never more than 1 side by side.
    WN1027 = flight("WN1027,DEN,MCO,2026-11-18T17:45,2026-11-18T23:40,737 MAX 8,3,1,Anytime,389.00,delayed,true")
    WN1052 = flight("WN1052,DEN,MCO,2026-11-19T09:00,2026-11-19T14:55,737 MAX 8,2,1,Business Select,471.00,delayed,true")

    def test_split_where_the_three_are_apart_is_flagged_not_seated_together(self):
        family = booking(4, "DEN", "MCO", "2026-11-18T08:00:00")
        options, message = rebooking_options(family, [self.WN1027, self.WN1052],
                                             adults=2, children=2)
        self.assertEqual([o["label"] for o in options], ["SPLIT 3 + 1, NOT seated together"])
        self.assertEqual(legs(options[0]), [("WN1027", 3), ("WN1052", 1)])
        self.assertIn("Single seat: 1 adult", options[0]["note"])
        self.assertEqual(message, "")


class IncompleteRows(unittest.TestCase):
    def test_cut_off_row_is_set_aside(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "flights.csv")
            with open(path, "w") as f:
                f.write(HEADER + "\n" + ",".join(WN1055.values()) + "\nWN1154,LAS,DEN,2026")
            complete, incomplete = load_csv(path)
        self.assertEqual([r["flight_no"] for r in complete], ["WN1055"])
        self.assertEqual([r["flight_no"] for r in incomplete], ["WN1154"])


if __name__ == "__main__":
    unittest.main()
