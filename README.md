# Southwest Storm Rebooking Assistant

An assistant that helps contact-center agents rebook passengers whose flights were cancelled by the November 2026 Denver snowstorm. For each cancelled booking, fixed rules decide which rebookings are allowed and a language model recommends one of them; the agent reviews it and confirms with the customer.

**Status:** a working first version of the API (FastAPI, Supabase and OpenRouter) in [service/](service/), built from [REBOOKING_SPEC.md](REBOOKING_SPEC.md). It has no sign-in and no screen for agents yet, so run it only on your own computer.

## The problem

Rebooking during a storm is slow, manual work. Agents lose time in three places: finding open flights, reseating larger parties, and checking fare waiver rules.

## How a rebooking is chosen

1. **Rules** ([service/planner.py](service/planner.py)) list the rebookings that are allowed: dates, airports, status, earliest departure, seats, ages and ranking.
2. **The model** picks one for each cancelled booking, reading the customer's note, and gives its reason. The prompt it receives is [service/prompts/rebooking.md](service/prompts/rebooking.md).
3. **A check** ([service/recommend.py](service/recommend.py)) refuses any answer that is not on the allowed list. It asks once more, then falls back to the rules' first choice and says so.
4. **The agent** accepts, edits or rejects it.

Booking details and notes are sent to OpenRouter. Passenger names are not.

## Key design rules

| Area | Rule |
|---|---|
| Human in control | The assistant never books, charges or contacts a customer. An agent checks every suggestion. |
| Ranking | 1. The whole party on one flight. 2. A 3 + 1 split with the three side by side. 3. If neither exists, a 3 + 1 split flagged "not seated together". |
| Large parties | 5 or more with no single flight get one split over as few flights as possible (up to four), for the agent to evaluate. |
| Order served | By cancellation time; "time critical" notes go first. |
| Travel dates | The original flight was cancelled 15 to 18 Nov 2026. The new flight departs 18 to 23 Nov 2026. |
| Out of scope | Requests outside the rules are flagged and sent to Revenue Management for manual review. |
| Families | Anyone under 18 travels with an adult from their party. One adult with minors is never split. |
| Fares | Waiver-eligible bookings pay no fare difference. Others pay only if the new fare is higher. No refund is ever promised. |

## Set up

You need Python 3, a Supabase project and an OpenRouter API key.

1. In Supabase, open the SQL Editor and run [service/schema.sql](service/schema.sql).
2. Create a `.env` file in the project root. Git ignores it, and it is the only place the service reads keys from.

```
SUPABASE_URL=your-project-url
SUPABASE_SERVICE_ROLE_KEY=your-secret-key
OPENROUTER_API_KEY=your-openrouter-key
# Optional: which model recommends the rebooking (this is the default)
OPENROUTER_MODEL=anthropic/claude-haiku-5.5
# Optional: treat this as today's date, to replay the storm
SERVICE_DATE=2026-11-18
```

3. Install the packages:

```bash
python3 -m venv .venv && .venv/bin/pip install -r service/requirements.txt
```

4. Load your bookings and flight CSV files (not included in this repo):

```bash
.venv/bin/python service/load_data.py BOOKINGS.csv FLIGHTS.csv
```

## Run the service

```bash
.venv/bin/uvicorn app:app --app-dir service --host 127.0.0.1 --port 8000
```

Then open http://127.0.0.1:8000/docs to try it.

| Request | What it does |
|---|---|
| `GET /bookings/{booking_id}` | Shows the booking. |
| `GET /bookings/{booking_id}/options` | Suggests flights, with who travels on each, a draft note and what the agent still has to check. Add `adults` and `children` to apply the family rules. Changes nothing. |
| `POST /bookings/{booking_id}/recommend` | Asks the model for one rebooking, with its reason and what to check. Books nothing. |
| `POST /bookings/{booking_id}/accept` | Records the agent's choice after the customer says yes, rechecks availability and takes the seats. Send `edit: true` and a `reason` for the agent's own arrangement, which must still follow the rules. |
| `POST /bookings/{booking_id}/reject` | Records why the agent turned a suggestion down. |

## Recommend a rebooking for every cancelled booking

```bash
.venv/bin/python service/allocate.py "../Proposed Rebooking Allocation.csv"
```

Asks the model once for each cancelled booking and writes its choice and reason, with seats open, taken and left (a split has one row per flight). No seat is recommended twice, time-critical booking notes go first and then bookings are served in the order their flights were cancelled, and nothing is booked. A run over 140 bookings takes about 10 minutes and costs a few cents with the default model. Add `--rules-only` to skip the model. The file names passengers, so keep it out of the repository.

## Run the tests

```bash
.venv/bin/python -m unittest discover -s service -v
```

The tests use a stand-in for the model, so they need no key and cost nothing. The flight rule and model-step tests also run with plain `python3`; the API tests are skipped if FastAPI is not installed.

## Known limits

- Seats are taken only when an agent accepts, so two parties can be offered the same ones. The second acceptance is refused if too few remain.
- Seat data gives only the largest block of side-by-side seats. After an acceptance the service assumes the seats came from that block.
- Onward connections are checked only when the onward flight is in the flight data. Otherwise they are flagged as not verified.
- The model reads booking notes when it picks, but only time-critical ones change the order bookings are served.
- The model can word its reason differently, or pick differently, from one run to the next. The agent checks every one.

---

Rules source: *Storm Travel Waiver Fare Rules Bulletin (Denver, November 2026)*, issued 15 Nov 2026.
