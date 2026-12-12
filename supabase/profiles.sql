-- Run after admin.sql: SQL Editor -> New query -> paste -> Run. Safe to re-run.
-- The display name a user picks for themselves. Kept in its own table (not in
-- Google's account data) so it can be shown elsewhere later.

create table if not exists public.profiles (
  user_id uuid primary key default auth.uid() references auth.users on delete cascade,
  display_name text not null check (char_length(trim(display_name)) between 2 and 40),
  updated_at timestamptz not null default now()
);
alter table public.profiles enable row level security;

-- Each user sees and edits only their own. Widen reading when a feature needs it.
drop policy if exists "own profile" on public.profiles;
create policy "own profile" on public.profiles for all to authenticated
  using (user_id = auth.uid()) with check (user_id = auth.uid());

grant select, insert, update on public.profiles to authenticated;
