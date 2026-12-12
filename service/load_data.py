"""Load the two CSV files into Supabase.

Usage: python3 load_data.py BOOKINGS.csv FLIGHTS.csv

Existing rows are left alone, so running it again never undoes seats already taken.
"""
import sys

from db import DatabaseError, Supabase
from flight_rules import load_csv


def upload(database, table, key, rows):
    database.request("POST", table, {"on_conflict": key}, rows,
                     prefer="resolution=ignore-duplicates,return=minimal")


def main(argv):
    if len(argv) != 3:
        sys.exit(__doc__)
    database = Supabase()
    for path, table, key in ((argv[1], "bookings", "booking_id"), (argv[2], "flights", "flight_no")):
        rows, incomplete = load_csv(path)
        for row in incomplete:
            print("SKIPPED incomplete row:", row.get(key))
        upload(database, table, key, rows)
        print(f"{table}: {len(rows)} rows sent")


if __name__ == "__main__":
    try:
        main(sys.argv)
    except DatabaseError as error:
        sys.exit(f"Database error {error.status} {error.code}: {error.message}")
