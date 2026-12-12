-- Run once in Supabase: SQL Editor -> New query -> paste -> Run.
-- Safe to re-run. Every table is locked to the signed-in owner (RLS).

create table if not exists public.favorites (
  user_id uuid not null default auth.uid() references auth.users on delete cascade,
  song_id text not null,
  created_at timestamptz not null default now(),
  primary key (user_id, song_id)
);

create table if not exists public.recent_plays (
  user_id uuid not null default auth.uid() references auth.users on delete cascade,
  song_id text not null,
  played_at timestamptz not null default now(),
  primary key (user_id, song_id)
);

create table if not exists public.playlists (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users on delete cascade,
  name text not null check (char_length(trim(name)) between 1 and 80),
  created_at timestamptz not null default now()
);

create table if not exists public.playlist_songs (
  playlist_id uuid not null references public.playlists on delete cascade,
  song_id text not null,
  added_at timestamptz not null default now(),
  primary key (playlist_id, song_id)
);

create table if not exists public.feedback (
  id bigint generated always as identity primary key,
  user_id uuid not null default auth.uid() references auth.users on delete cascade,
  email text default (auth.jwt() ->> 'email'),
  message text not null check (char_length(trim(message)) between 3 and 2000),
  created_at timestamptz not null default now()
);

alter table public.favorites      enable row level security;
alter table public.recent_plays   enable row level security;
alter table public.playlists      enable row level security;
alter table public.playlist_songs enable row level security;
alter table public.feedback       enable row level security;

drop policy if exists "own favorites" on public.favorites;
create policy "own favorites" on public.favorites for all to authenticated
  using (user_id = auth.uid()) with check (user_id = auth.uid());

drop policy if exists "own recent plays" on public.recent_plays;
create policy "own recent plays" on public.recent_plays for all to authenticated
  using (user_id = auth.uid()) with check (user_id = auth.uid());

drop policy if exists "own playlists" on public.playlists;
create policy "own playlists" on public.playlists for all to authenticated
  using (user_id = auth.uid()) with check (user_id = auth.uid());

drop policy if exists "songs of own playlists" on public.playlist_songs;
create policy "songs of own playlists" on public.playlist_songs for all to authenticated
  using (exists (select 1 from public.playlists p where p.id = playlist_id and p.user_id = auth.uid()))
  with check (exists (select 1 from public.playlists p where p.id = playlist_id and p.user_id = auth.uid()));

-- Feedback: users can send it but not read it. You read it in Table Editor.
drop policy if exists "send feedback" on public.feedback;
create policy "send feedback" on public.feedback for insert to authenticated
  with check (user_id = auth.uid() and email is not distinct from (auth.jwt() ->> 'email'));

grant usage on schema public to authenticated;
grant select, insert, update, delete on
  public.favorites, public.recent_plays, public.playlists, public.playlist_songs
  to authenticated;
grant insert on public.feedback to authenticated;
