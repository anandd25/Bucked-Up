INSERT:

do $$
declare
  uid uuid := (select id from auth.users where email = 'demo@buckedup.test');  -- change this
begin
  if uid is null then
    raise exception 'No user with that email. Create it under Authentication > Users first.';
  end if;

  insert into profiles (user_id, name, monthly_income, savings_goal)
  values (uid, 'Demo User', 85000, 15000)
  on conflict (user_id) do nothing;

  with days as (
    select g::date as d from generate_series(current_date - 180, current_date, interval '1 day') g
  ),
  r as (
    select d, 'ACME CORP SALARY'::text as m, 85000::numeric as amt, 'credit'::text as dir, 'Income'::text as cat, 'P2M'::text as kind
      from days where extract(day from d)::int = 1
    union all select d, 'Landlord Rent', 22000, 'debit', 'Bills', 'P2P' from days where extract(day from d)::int = 2
    union all select d, 'BESCOM Electricity', 1650 + (extract(month from d)::int % 4) * 50, 'debit', 'Bills', 'P2M' from days where extract(day from d)::int = 5
    union all select d, 'Netflix', 649, 'debit', 'Entertainment', 'P2M' from days where extract(day from d)::int = 8
    union all select d, 'Spotify', 119, 'debit', 'Entertainment', 'P2M' from days where extract(day from d)::int = 9
    union all select d, 'Jio Recharge', 299, 'debit', 'Bills', 'P2M' from days where extract(day from d)::int = 12
    union all select d, 'Zomato', 420 + (extract(day from d)::int * 7) % 200, 'debit', 'Food', 'P2M' from days where extract(day from d)::int in (3, 18)
    union all select d, 'Swiggy', 180 + (extract(doy from d)::int * 13) % 270, 'debit', 'Food', 'P2M' from days where extract(dow from d)::int in (2, 5)
    union all select d, 'Uber India', 140 + (extract(doy from d)::int * 17) % 190, 'debit', 'Travel', 'P2M' from days where extract(dow from d)::int = 6
    union all select d, 'Apollo Pharmacy', 380 + (extract(month from d)::int * 97) % 400, 'debit', 'Health', 'P2M' from days where extract(day from d)::int = 21
    union all select d, 'Amazon Pay', 899 + (extract(month from d)::int * 401) % 1400, 'debit', 'Shopping', 'P2M' from days where extract(day from d)::int = 24
    union all select current_date - 2, 'Croma Electronics', 38500, 'debit', 'Shopping', 'P2M'   -- one unusual purchase
  )
  insert into transactions
    (user_id, txn_date, amount, direction, raw_description, merchant, kind, category,
     category_source, category_confidence, status, flags, dedupe_hash)
  select uid, d, amt, dir, 'UPI/' || m, m, kind, cat,
         'sample', 1, 'ok', '{}', 'sample:' || d || ':' || m
  from r
  on conflict (user_id, dedupe_hash) do nothing;
end $$;


DELETE:
delete from transactions
where user_id = (select id from auth.users where email = 'demo@buckedup.test')  -- change this
  and dedupe_hash like 'sample:%';
