# Prompt Notes: Storm Rebooking Assistant

A cleaned-up version of the original notes. Decisions already made are listed in Section 6, and what is still open is in Section 7.

## 1. Goal

Build an assistant that helps Southwest Airlines contact-center agents rebook passengers whose flights were cancelled by the November 2026 Denver snowstorm. The assistant suggests; the agent decides and confirms with the customer.

## 2. Reference material

- *Storm Travel Waiver Fare Rules Bulletin (Denver, November 2026)*, the source of truth for rules and fares. Do not contradict it.
- 60 logged storm calls (CL-001 to CL-060), used to see where agents lose time: finding flights, reseating parties, and checking waiver rules.
- One senior-agent interview, used for how the work is actually done today.

## 3. What the assistant must do

| Requirement | Detail |
|---|---|
| Suggest only valid flights | New flight departs 18 to 23 Nov 2026 inclusive; same airports; not cancelled; enough open seats; not earlier than the customer's earliest acceptable departure |
| Keep the two date ranges apart | **15 to 18 Nov** is when the *original* flight was cancelled (clause 1.1). **18 to 23 Nov** is when the *new* flight departs (clause 2.1). The waiver stays in force through 23 Nov (clause 1.5) |
| Flag out-of-scope requests | Outside the date window, alternate airports, or made after 23 Nov: show "OUT OF SCOPE" with the clause, offer no flights, route to Revenue Management |
| Rank the options | 1. The whole party on one flight, even if not side by side. 2. A 3 + 1 split with the three side by side. 3. Only if neither exists, a 3 + 1 split flagged "not seated together" |
| Check onward connections | Do not suggest a flight that arrives too late. If the onward flight is not in the data, flag the connection as not verified |
| Serve bookings in order | Earliest cancellation time first. Time-critical booking notes (for example a funeral) jump the line |
| Apply fare rules exactly | Waiver eligible: no fare difference either way. Not eligible: fare difference only when the new fare is higher, shown as an estimate. The assistant never promises a refund; the agent decides |
| Recommend one rebooking per cancelled booking | A language model picks one of the rebookings the rules allow and gives its reason. Anything else is refused |
| Keep the agent in control | The agent accepts, edits (with a reason) or rejects every suggestion, after the customer says yes. An edit must still follow the rules. The assistant never books or contacts customers |

## 4. How to split larger parties (especially families)

Parties of 4 are split 3 + 1, following the ranking in Section 3. No split is offered when one flight seats the whole party side by side. A party of 5 or more that fits no flight gets one suggested split over as few flights as possible (up to four), for the agent to evaluate. Parties of 2 or 3 that fit no flight go to the agent.

1. **Minors travel with an adult.** Anyone under 18 needs at least one adult (18 or over) from their party on the same flight.
2. **A party of adults only** (for example four adults) can be split any way.
3. **Siblings do not count as adults.** Even similar-age siblings, as long as all are under 18, always need an adult if the party is split.
4. **One adult with minors: never split.** The whole party stays on the same flight (a later one if needed), or goes to a supervisor.
5. Aim for two flights, close together. Every flight with a minor needs its own adult.
6. Nobody is charged because of a split. Each flight must meet the scope rules.

## 5. Deliverables

- `REBOOKING_SPEC.md` at the repository root, kept concise (two pages was the target), written so a new employee can follow it without help. It covers suggestions (with an example), agent confirmation, split parties, fare rules, both date ranges, and a short glossary.
- This file, `PROMPT_NOTES.md`, and `ORIGINAL_PROMPT_NOTES.md`, which holds the original notes word for word.
- `README.md`, a short project overview.
- `service/`, a FastAPI service on Supabase that asks a model through OpenRouter, with its prompt, database script, data loader, tests, and a script that recommends a rebooking for every cancelled booking without booking anything. Keys are read only from `.env`.
- All of them live at the root of a new **public** GitHub repository named `southwest-rebooking-assistant`.

## 6. Decisions made

1. **Age:** anyone under 18 is a minor and needs at least one adult from their party. Adults-only parties can be split freely.
2. **Dates:** 15 to 18 Nov covers the original flight's cancellation; 18 to 23 Nov covers the new flight's departure only. Both are stated in the spec so they are not confused.
3. **Refunds:** the assistant never promises one. It suggests, and the agent decides.
4. **Agent check:** reviewing every suggestion before it reaches the customer is mandatory.
5. **Repository:** public, named `southwest-rebooking-assistant`.
6. **Ranking:** all on one flight, then a side-by-side 3 + 1 split, then a flagged split. Side by side is a preference, not a hard rule.
7. **Large parties:** 5 or more may be spread over up to four flights, as a suggestion the agent confirms.
8. **Order served:** cancellation time, with only time-critical notes jumping the line.

## 7. Known limits

- **Seat blocks:** the seat data gives only the largest block of side-by-side seats, so the agent confirms seating on the seat screen.
- **No seat holds:** two parties can be offered the same seats.
- **Onward connections:** none of the onward flights are in the current flight data, so those connections cannot be verified.
- **No sign-in or agent screen yet:** the service runs on one computer only.

## 8. The prompt the service sends

The service asks a language model for one rebooking per cancelled booking. The prompt is [service/prompts/rebooking.md](service/prompts/rebooking.md), kept in one place so this file and the code cannot drift apart. Each request attaches the booking (without the passenger's name) and the rebookings the rules allow, and the reply names one of them:

```json
{"option_id": "A", "reason": "One or two sentences for the agent.", "note_met": true, "agent_checks": ["..."]}
```

The default model is `anthropic/claude-haiku-5.5` through OpenRouter.

## 9. Prompt used to draft the spec

This one was for writing `REBOOKING_SPEC.md`. The service does not use it.

> You are helping design an assistant for Southwest Airlines contact-center agents who rebook customers after the November 2026 Denver snowstorm. Use the attached *Storm Travel Waiver Fare Rules Bulletin* as the only source of rules.
>
> Two date ranges apply. The original flight must have been cancelled between 15 and 18 November 2026 (clause 1.1). The new flight must depart between 18 and 23 November 2026 inclusive (clause 2.1), on the original airport pair, not cancelled, and not earlier than the customer's earliest acceptable departure. The waiver stays in force through 23 November (clause 1.5). Flag requests outside these limits as out of scope and route them to Revenue Management without offering flights.
>
> Offer only flights with enough open seats, and rank the options: first, one flight with the whole party, even if not side by side; second, a 3 + 1 split with the three side by side; only if neither exists, a 3 + 1 split flagged "not seated together" for the agent to decide. Offer no split when one flight seats everyone side by side. Never count the same flight's seats twice. Anyone under 18 must have at least one adult from their party on the same flight, and siblings under 18 never count as adults. Adults-only parties can be split any way. A party with only one adult and any minors can never be split and must stay on one flight. Keep the number of flights to a minimum. The 3 + 1 split is for parties of 4; a party of 5 or more that fits no flight gets a suggested split over up to four flights, each with an adult if there are minors, for the agent to evaluate.
>
> Serve bookings by cancellation time, earliest first, letting only time-critical booking notes jump the line. Do not suggest a flight that arrives too late for an onward connection, and if the connection cannot be checked, say so.
>
> Apply the bulletin's fare rules exactly: no fare difference for waiver-eligible bookings, and the original fare-class rules for the rest. Never promise a refund; suggest, and leave the decision to the agent. The assistant never books or contacts customers, and an agent reviews every suggestion before it reaches the customer.
>
> Before writing anything, list what is unclear and what you would assume. Then produce a concise `REBOOKING_SPEC.md`, aiming for two pages, written for a new employee, covering suggestions, agent confirmation, split parties, fare rules, and both date ranges.
