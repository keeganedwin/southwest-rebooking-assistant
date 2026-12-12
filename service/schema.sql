-- Run once in Supabase (SQL Editor > New query > paste > Run). Safe to run again.

create table if not exists public.bookings (
  booking_id text primary key,
  party_size int not null check (party_size > 0),
  lead_passenger_name text not null,
  cancelled_flight_no text not null,
  origin_airport text not null,
  destination_airport text not null,
  scheduled_departure timestamp not null,
  cancellation_time timestamp not null,
  fare_class text not null,
  fare_paid_usd numeric(10,2) not null,
  waiver_eligible boolean not null,
  onward_connection_flight_no text not null default '',
  has_checked_bags boolean not null,
  needs_wheelchair_assist boolean not null,
  travels_with_infant boolean not null,
  loyalty_tier text not null,
  hotel_voucher_issued boolean not null,
  earliest_acceptable_departure timestamp not null,
  agent_note text not null default ''
);

create table if not exists public.flights (
  flight_no text primary key,
  origin_airport text not null,
  destination_airport text not null,
  departure_datetime timestamp not null,
  arrival_datetime timestamp not null,
  aircraft_type text not null,
  open_seats_total int not null check (open_seats_total >= 0),
  open_seats_adjacent_max int not null
    check (open_seats_adjacent_max between 0 and open_seats_total),
  fare_class_open text not null,
  base_fare_usd numeric(10,2) not null,
  flight_status text not null,
  weather_risk_flag boolean not null
);

create table if not exists public.decisions (
  id bigint generated always as identity primary key,
  booking_id text not null references public.bookings,
  action text not null check (action in ('accepted', 'rejected')),
  legs jsonb not null,
  agent text not null,
  reason text not null default '',
  note text not null default '',
  created_at timestamptz not null default now()
);

-- A booking can only be rebooked once.
create unique index if not exists one_accepted_per_booking
  on public.decisions (booking_id) where action = 'accepted';

-- Row level security with no policies: the publishable key can read nothing.
-- Only the service, using the secret key, can reach these tables.
alter table public.bookings enable row level security;
alter table public.flights enable row level security;
alter table public.decisions enable row level security;
revoke all on public.bookings, public.flights, public.decisions from anon, authenticated;
grant select, insert, update, delete
  on public.bookings, public.flights, public.decisions to service_role;

-- Records an agent's acceptance and takes the seats, all or nothing.
create or replace function public.accept_rebooking(
  p_booking_id text, p_legs jsonb, p_agent text, p_note text
) returns bigint
language plpgsql
set search_path = public
as $$
declare
  leg jsonb;
  wanted int;
  decision_id bigint;
begin
  insert into decisions (booking_id, action, legs, agent, note)
  values (p_booking_id, 'accepted', p_legs, p_agent, p_note)
  returning id into decision_id;

  for leg in select value from jsonb_array_elements(p_legs) order by value->>'flight_no' loop
    wanted := (leg->>'seats')::int;
    update flights
       set open_seats_total = open_seats_total - wanted,
           -- Assume the seats came out of the largest block, so "together" is never overstated.
           open_seats_adjacent_max = least(greatest(open_seats_adjacent_max - wanted, 1),
                                           open_seats_total - wanted)
     where flight_no = leg->>'flight_no'
       and open_seats_total >= wanted
       and flight_status in ('scheduled', 'delayed');
    if not found then
      raise exception 'seats_gone %', leg->>'flight_no';
    end if;
  end loop;

  return decision_id;
end;
$$;

revoke execute on function public.accept_rebooking(text, jsonb, text, text)
  from public, anon, authenticated;
grant execute on function public.accept_rebooking(text, jsonb, text, text) to service_role;
