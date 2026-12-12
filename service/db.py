"""Small Supabase (PostgREST) client using only the standard library.

Uses the secret key, so it must run on the server only.
"""
import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def setting(name):
    """A value from the project's .env file, the only place keys are kept."""
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() == name:
                return value.strip()
    return ""


class DatabaseError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


class Supabase:
    def __init__(self):
        self.url = setting("SUPABASE_URL").rstrip("/")
        self.key = setting("SUPABASE_SERVICE_ROLE_KEY")
        if not self.url or not self.key:
            raise DatabaseError(0, "config", "SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY is missing")

    def request(self, method, path, params=None, body=None, prefer=None):
        url = f"{self.url}/rest/v1/{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {"apikey": self.key, "Content-Type": "application/json",
                   "User-Agent": "rebooking-service"}
        if prefer:
            headers["Prefer"] = prefer
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                text = response.read()
        except urllib.error.HTTPError as error:
            detail = json.loads(error.read() or b"{}")
            raise DatabaseError(error.code, detail.get("code", ""), detail.get("message", "")) from None
        except urllib.error.URLError as error:
            raise DatabaseError(0, "network", str(error.reason)) from None
        return json.loads(text) if text else None

    def booking(self, booking_id):
        rows = self.request("GET", "bookings", {"booking_id": f"eq.{booking_id}"})
        return rows[0] if rows else None

    def flights(self, origin, destination):
        return self.request("GET", "flights", {"origin_airport": f"eq.{origin}",
                                               "destination_airport": f"eq.{destination}"})

    def flight(self, flight_no):
        rows = self.request("GET", "flights", {"flight_no": f"eq.{flight_no}"})
        return rows[0] if rows else None

    def everything(self, table):
        return self.request("GET", table, {"select": "*"})

    def set_reason(self, decision_id, reason):
        self.request("PATCH", "decisions", {"id": f"eq.{decision_id}"}, {"reason": reason},
                     prefer="return=minimal")

    def accepted(self, booking_id):
        rows = self.request("GET", "decisions", {"booking_id": f"eq.{booking_id}",
                                                 "action": "eq.accepted"})
        return rows[0] if rows else None

    def accept(self, booking_id, legs, agent, note):
        return self.request("POST", "rpc/accept_rebooking", body={
            "p_booking_id": booking_id, "p_legs": legs, "p_agent": agent, "p_note": note})

    def reject(self, booking_id, legs, agent, reason):
        self.request("POST", "decisions", body={
            "booking_id": booking_id, "action": "rejected", "legs": legs,
            "agent": agent, "reason": reason}, prefer="return=minimal")
