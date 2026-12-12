"""Rebooking assistant API. It suggests; only an agent's decision changes anything.

Run from the project root:
    .venv/bin/uvicorn app:app --app-dir service --host 127.0.0.1 --port 8000
Then open http://127.0.0.1:8000/docs

There is no sign-in yet, so keep it on 127.0.0.1.
"""
from datetime import date

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from db import DatabaseError, Supabase, setting
from llm import ModelError, ask
from planner import documentation_note, edit_problem, plan
from recommend import OPTIONS_PER_BOOKING, recommend

app = FastAPI(title="Storm Rebooking Assistant")


def get_database():
    return Supabase()


def get_model():
    return ask


def today():
    """SERVICE_DATE in .env lets you replay the November 2026 storm on a later date."""
    value = setting("SERVICE_DATE")
    return date.fromisoformat(value) if value else date.today()


@app.exception_handler(DatabaseError)
def database_failed(request, error):
    return JSONResponse(status_code=502, content={"detail": f"Database: {error.message}"})


class Leg(BaseModel):
    flight_no: str
    seats: int = Field(gt=0)


class Acceptance(BaseModel):
    agent: str = Field(min_length=1)
    flights: list[Leg] = Field(min_length=1)
    customer_confirmed: bool
    adults: int | None = Field(default=None, ge=0)
    children: int | None = Field(default=None, ge=0)
    edit: bool = False          # True when the agent arranges something other than a suggestion.
    reason: str = ""
    note: str | None = None     # The agent's reviewed version of the draft note.


class Rejection(BaseModel):
    agent: str = Field(min_length=1)
    flights: list[Leg] = Field(min_length=1)
    reason: str = Field(min_length=1)


def find_booking(database, booking_id):
    booking = database.booking(booking_id)
    if not booking:
        raise HTTPException(404, "No such booking")
    return booking


def route_flights(database, booking):
    """Flights on the booking's route, and its onward flight if we have it."""
    onward = booking["onward_connection_flight_no"]
    return (database.flights(booking["origin_airport"], booking["destination_airport"]),
            database.flight(onward) if onward else None)


def current_plan(database, booking, adults=None, children=None, limit=3):
    flights, connection = route_flights(database, booking)
    try:
        return plan(booking, flights, today(), adults, children, limit, connection)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


@app.get("/health")
def health():
    return {"status": "ok", "service_date": today().isoformat()}


@app.get("/bookings/{booking_id}")
def read_booking(booking_id: str, database=Depends(get_database)):
    return find_booking(database, booking_id)


@app.get("/bookings/{booking_id}/options")
def options(booking_id: str, adults: int | None = None, children: int | None = None,
            database=Depends(get_database)):
    booking = find_booking(database, booking_id)
    if database.accepted(booking_id):
        return {"status": "ALREADY REBOOKED", "reasons": [], "options": []}
    return current_plan(database, booking, adults, children)


@app.exception_handler(ModelError)
def model_failed(request, error):
    return JSONResponse(status_code=502, content={"detail": f"Model: {error.message}"})


@app.post("/bookings/{booking_id}/recommend")
def recommendation(booking_id: str, adults: int | None = None, children: int | None = None,
                   database=Depends(get_database), model=Depends(get_model)):
    """Asks the model to pick one allowed rebooking. Books nothing."""
    booking = find_booking(database, booking_id)
    if database.accepted(booking_id):
        return {"booking_id": booking_id, "status": "ALREADY REBOOKED", "recommendation": None}
    result = current_plan(database, booking, adults, children, limit=OPTIONS_PER_BOOKING)
    picked = recommend(booking, result, model)
    return {"booking_id": booking_id,
            "status": "RECOMMENDED" if picked["option"] else "AGENT REVIEW",
            "recommendation": picked["option"], "reason": picked["reason"],
            "note_met": picked["note_met"], "booking_note": result["booking_note"],
            "agent_checks": picked["agent_checks"] + result["agent_to_do"],
            "chosen_by": picked["chosen_by"]}


@app.post("/bookings/{booking_id}/accept")
def accept(booking_id: str, choice: Acceptance, database=Depends(get_database)):
    booking = find_booking(database, booking_id)
    if database.accepted(booking_id):
        raise HTTPException(409, "This booking is already rebooked")
    if not choice.customer_confirmed:
        raise HTTPException(422, "Get the customer's yes first")
    if len(choice.flights) > 1 and (choice.adults is None or choice.children is None):
        raise HTTPException(422, "Confirm ages (adults and children) before splitting a party")
    legs = [leg.model_dump() for leg in choice.flights]

    # Recheck against live seats: never trust what the screen showed earlier.
    if choice.edit:
        if not choice.reason.strip():
            raise HTTPException(422, "Say why you changed the suggestion")
        flights, connection = route_flights(database, booking)
        problem = edit_problem(booking, flights, legs, today(), choice.adults,
                               choice.children, connection)
        if problem:
            raise HTTPException(409, problem)
    else:
        result = current_plan(database, booking, choice.adults, choice.children, limit=1000)
        wanted = sorted((leg["flight_no"], leg["seats"]) for leg in legs)
        offered = [sorted((f["flight_no"], f["seats"]) for f in o["flights"])
                   for o in result["options"]]
        if wanted not in offered:
            raise HTTPException(409, "That choice is not a valid option now. Ask for options "
                                     "again, or send edit=true with a reason.")

    note = choice.note or documentation_note(booking, legs)
    waiver_line = f"STORM WAIVER DEN NOV26 {booking_id}"
    if booking["waiver_eligible"] and waiver_line not in note:
        raise HTTPException(422, f"The note must keep the line: {waiver_line}")
    try:
        decision_id = database.accept(booking_id, legs, choice.agent, note)
    except DatabaseError as error:
        if "seats_gone" in error.message or error.code == "23505":
            raise HTTPException(409, "Seats or booking were just taken. Ask for options again.") from None
        raise
    if choice.reason.strip():
        database.set_reason(decision_id, choice.reason.strip())
    return {"decision_id": decision_id, "documentation_note": note}


@app.post("/bookings/{booking_id}/reject")
def reject(booking_id: str, choice: Rejection, database=Depends(get_database)):
    find_booking(database, booking_id)
    database.reject(booking_id, [leg.model_dump() for leg in choice.flights],
                    choice.agent, choice.reason)
    response = {"recorded": True}
    if len(choice.flights) > 1:
        response["next"] = "If the customer refuses a split, escalate to a supervisor."
    return response
