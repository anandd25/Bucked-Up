-- BUCKED UP: schema, constraints, indexes and row-level security.
-- Run in the Supabase SQL editor (or `supabase db push`). The API uses the service-role key for writes;
-- RLS below additionally guarantees that a user's own JWT can only ever read that user's rows.

create extension if not exists pgcrypto;

create table if not exists profiles (
  user_id uuid primary key references auth.users(id) on delete cascade,
  name text not null default '',
  monthly_income numeric(14,2) not null default 0 check (monthly_income >= 0),
  current_balance numeric(14,2),
  savings_goal numeric(14,2) not null default 0 check (savings_goal >= 0),
  alert_threshold int not null default 80 check (alert_threshold between 1 and 100),
  created_at timestamptz not null default now()
);

create table if not exists imports (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  file_name text not null,
  file_hash text not null,
  status text not null check (status in ('analysed','approved','discarded')),
  rows jsonb not null default '[]',          -- staged rows; emptied once approved or discarded
  quarantine jsonb not null default '[]',    -- rows that could not be parsed, with reasons
  insights jsonb not null default '{}',
  closing_balance numeric(14,2),
  added int, skipped int,
  created_at timestamptz not null default now()
);
create index if not exists imports_user_idx on imports (user_id, created_at desc);

create table if not exists transactions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  txn_date date not null,
  amount numeric(14,2) not null check (amount > 0),
  direction text not null check (direction in ('debit','credit')),
  raw_description text not null default '',   -- VPAs and phone numbers are masked before storage
  merchant text not null default 'Unknown',
  upi_ref text,
  counterparty text,                          -- masked handle only
  kind text not null default 'OTHER' check (kind in ('P2M','P2P','OTHER')),
  category text not null default 'Other' check (category in ('Food','Travel','Shopping','Entertainment','Bills','Health','Income','Other')),
  category_source text not null default 'none',
  category_confidence numeric(4,3) not null default 0,
  status text not null default 'ok' check (status in ('ok','needs_review','duplicate')),
  flags text[] not null default '{}',
  dedupe_hash text not null,
  import_id uuid references imports(id) on delete set null,
  created_at timestamptz not null default now(),
  unique (user_id, dedupe_hash)
);
create index if not exists txn_user_date_idx on transactions (user_id, txn_date desc);
create index if not exists txn_user_cat_idx on transactions (user_id, category);

create table if not exists merchant_rules (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  pattern text not null,
  category text not null,
  source text not null default 'user',
  created_at timestamptz not null default now(),
  unique (user_id, pattern)
);

create table if not exists budgets (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  category text not null,
  limit_amount numeric(14,2) not null check (limit_amount >= 0),
  created_at timestamptz not null default now(),
  unique (user_id, category)
);

create table if not exists goals (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  name text not null,
  goal_type text not null default 'Other',
  target_amount numeric(14,2) not null check (target_amount > 0),
  saved_amount numeric(14,2) not null default 0 check (saved_amount >= 0),
  target_date date not null,
  reached_at date,
  created_at timestamptz not null default now()
);

create table if not exists goal_contributions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  goal_id uuid not null,
  amount numeric(14,2) not null check (amount > 0),
  created_at timestamptz not null default now()
);

create table if not exists recurring_items (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  name text not null,
  group_name text not null default 'Other',
  kind text not null default 'bill',
  amount numeric(14,2) not null check (amount >= 0),
  cycle text not null default 'Monthly' check (cycle in ('Weekly','Monthly','Yearly')),
  next_due date not null,
  last_paid date,
  remind_days_before int not null default 3,
  remind_channel text not null default 'in_app',
  remind_enabled boolean not null default true,
  auto_detected boolean not null default false,
  created_at timestamptz not null default now()
);
create index if not exists recurring_due_idx on recurring_items (user_id, next_due);

create table if not exists alert_dismissals (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  alert_id text not null,
  created_at timestamptz not null default now(),
  unique (user_id, alert_id)
);

create table if not exists proposals (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  type text not null,
  payload jsonb not null,
  reason text not null default '',
  status text not null default 'pending' check (status in ('pending','applied','rejected','failed')),
  run_id uuid,
  result jsonb,
  decided_at timestamptz,
  created_at timestamptz not null default now()
);
create index if not exists proposals_user_idx on proposals (user_id, status, created_at desc);

create table if not exists agent_runs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  trigger text not null,
  intent text,
  status text not null,
  mode text,
  duration_ms int,
  trace_id text,
  created_at timestamptz not null default now()
);

create table if not exists agent_steps (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  run_id uuid not null,
  seq int not null,
  agent text not null,
  step text not null,
  detail text,
  ms int,
  created_at timestamptz not null default now()
);

-- Append-only, hash-chained audit trail. No FK to auth.users so it survives account deletion; it holds no PII.
create table if not exists audit_logs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null,
  seq int not null,
  ts text not null,
  actor text not null,
  action text not null,
  entity_type text not null default '',
  entity_id text not null default '',
  payload jsonb not null default '{}',
  trace_id text,
  prev_hash text not null,
  hash text not null,
  created_at timestamptz not null default now(),
  unique (user_id, seq)
);

create or replace function audit_logs_immutable() returns trigger language plpgsql as $$
begin
  raise exception 'audit_logs is append-only';
end $$;
drop trigger if exists audit_no_update on audit_logs;
create trigger audit_no_update before update or delete on audit_logs
  for each row execute function audit_logs_immutable();

-- ---------------------------------------------------------------- row-level security
do $$
declare t text;
begin
  foreach t in array array['profiles','imports','transactions','merchant_rules','budgets','goals','goal_contributions',
                           'recurring_items','alert_dismissals','proposals','agent_runs','agent_steps','audit_logs']
  loop
    execute format('alter table %I enable row level security', t);
    execute format('drop policy if exists owner_read on %I', t);
    execute format('create policy owner_read on %I for select to authenticated using (user_id = auth.uid())', t);
    execute format('revoke all on %I from anon', t);
    execute format('revoke insert, update, delete on %I from authenticated', t);  -- writes go through the API only
  end loop;
end $$;
