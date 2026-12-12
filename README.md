# Southwest Storm Rebooking Assistant

A product specification for an assistant that helps contact-center agents rebook passengers whose flights were cancelled by the November 2026 Denver snowstorm. The assistant suggests options; the agent reviews them and confirms with the customer.

**Status:** specification, plus a first version of the flight filtering and ranking rules in [service/](service/). It is not a running service yet: onward connections, original cancellation dates and request dates are not checked in code.

## The problem

Rebooking during a storm is slow, manual work. Agents lose time in three places: finding open flights, reseating larger parties, and checking fare waiver rules.

## Key design rules

| Area | Rule |
|---|---|
| Human in control | The assistant never books, charges or contacts a customer. An agent checks every suggestion. |
| Ranking | 1. The whole party on one flight. 2. A 3 + 1 split with the three side by side. 3. If neither exists, a 3 + 1 split flagged "not seated together". |
| Travel dates | The original flight was cancelled 15 to 18 Nov 2026. The new flight departs 18 to 23 Nov 2026. |
| Out of scope | Requests outside the rules are flagged and sent to Revenue Management for manual review. |
| Families | Anyone under 18 travels with an adult from their party. One adult with minors is never split. |
| Fares | Waiver-eligible bookings pay no fare difference. Others pay only if the new fare is higher. No refund is ever promised. |

## Run the tests

Python 3, no extra packages:

```bash
python3 -m unittest discover -s service -v
```

## Known limits

Seat data gives only the largest block of side-by-side seats, and no seats are held, so two parties can be offered the same ones.

---

Rules source: *Storm Travel Waiver Fare Rules Bulletin (Denver, November 2026)*, issued 15 Nov 2026.
