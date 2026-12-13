-- Run after schema.sql: SQL Editor -> New query -> paste -> Run. Safe to re-run.
--
-- Admins get no direct access to other people's rows. Everything goes through
-- the functions below, each of which checks the caller's permission itself.

-- Play counting, for "popular songs". One row per user and song.
alter table public.recent_plays add column if not exists play_count integer not null default 1;

create or replace function public.count_play() returns trigger
language plpgsql set search_path = '' as $$
begin
  -- The server decides both values, whatever the browser sent.
  new.play_count := case when tg_op = 'INSERT' then 1 else old.play_count + 1 end;
  new.played_at := now();
  return new;
end $$;
drop trigger if exists count_play on public.recent_plays;
create trigger count_play before insert or update on public.recent_plays
  for each row execute function public.count_play();

-- Signed-in plays per user, song and day, for rankings over a period.
-- recent_plays keeps only each song's last play and all-time count.
create table if not exists public.user_daily_plays (
  user_id uuid not null references auth.users on delete cascade,
  song_id text not null,
  day date not null,
  plays integer not null default 1,
  primary key (user_id, day, song_id)
);
-- No grants and no policies: only the trigger below writes to it.
alter table public.user_daily_plays enable row level security;
revoke all on public.user_daily_plays from anon, authenticated;

-- "after" runs once per play; a "before" trigger would run twice on an upsert.
create or replace function public.log_daily_play() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  insert into public.user_daily_plays as d (user_id, song_id, day)
  values (new.user_id, new.song_id, (now() at time zone 'Asia/Dhaka')::date)
  on conflict (user_id, day, song_id) do update set plays = d.plays + 1;
  return null;
end $$;
drop trigger if exists log_daily_play on public.recent_plays;
create trigger log_daily_play after insert or update on public.recent_plays
  for each row execute function public.log_daily_play();

-- Plays by listeners who aren't signed in: one row per song and day, with
-- nothing about who listened. To wipe them: truncate public.anon_plays;
create table if not exists public.anon_plays (
  song_id text not null,
  day date not null,
  plays integer not null default 1,
  last_played timestamptz not null default now(),
  primary key (song_id, day)
);
-- No grants and no policies: only the functions below can touch it.
alter table public.anon_plays enable row level security;
revoke all on public.anon_plays from anon, authenticated;

-- Anyone can call this, so the counts can be inflated. It only accepts text
-- shaped like a song id, which keeps arbitrary content out.
create or replace function public.log_play(song text) returns void
language sql security definer set search_path = '' as $$
  insert into public.anon_plays as p (song_id, day)
  select song, (now() at time zone 'Asia/Dhaka')::date
  where song ~ '^[0-9a-f]{10}$'
  on conflict (song_id, day) do update set plays = p.plays + 1, last_played = now();
$$;

-- Admins. No grants and no policies: only the functions below can touch it.
create table if not exists public.admins (
  email text primary key check (email = lower(email)),
  is_owner boolean not null default false,
  can_users boolean not null default false,   -- accounts and their lists
  can_stats boolean not null default false,   -- song statistics
  can_admins boolean not null default false,  -- add and remove admins
  created_at timestamptz not null default now()
);
alter table public.admins enable row level security;
revoke all on public.admins from anon, authenticated;

insert into public.admins (email, is_owner, can_users, can_stats, can_admins)
values ('ahmadbinrafiq@gmail.com', true, true, true, true)
on conflict (email) do update
  set is_owner = true, can_users = true, can_stats = true, can_admins = true;

-- The caller's admin row, only if their email address is confirmed.
create or replace function public.current_admin() returns public.admins
language sql stable security definer set search_path = '' as $$
  select a.* from public.admins a
  join auth.users u on lower(u.email) = a.email
  where u.id = auth.uid() and u.email_confirmed_at is not null
$$;

create or replace function public.require_admin(perm text) returns void
language plpgsql stable security definer set search_path = '' as $$
declare me public.admins := public.current_admin();
begin
  if not coalesce(case perm
      when 'users' then me.can_users
      when 'stats' then me.can_stats
      when 'admins' then me.can_admins end, false) then
    raise exception 'not allowed' using errcode = '42501';
  end if;
end $$;

create or replace function public.my_admin_access() returns jsonb
language sql stable security definer set search_path = '' as $$
  select case when me.email is null then null else to_jsonb(me) end
  from public.current_admin() me
$$;

create or replace function public.admin_users() returns jsonb
language plpgsql stable security definer set search_path = '' as $$
begin
  perform public.require_admin('users');
  return (select coalesce(jsonb_agg(t), '[]') from (
    select u.id, u.email,
      coalesce(u.raw_user_meta_data ->> 'full_name', '') as name,
      u.created_at as joined, u.last_sign_in_at as last_seen,
      (select count(*) from public.favorites f where f.user_id = u.id) as favorites,
      (select count(*) from public.playlists p where p.user_id = u.id) as playlists,
      (select coalesce(sum(r.play_count), 0) from public.recent_plays r where r.user_id = u.id) as plays
    from auth.users u order by u.created_at desc) t);
end $$;

create or replace function public.admin_user_lists(target uuid) returns jsonb
language plpgsql stable security definer set search_path = '' as $$
begin
  perform public.require_admin('users');
  return jsonb_build_object(
    'favorites', (select coalesce(jsonb_agg(f.song_id order by f.created_at desc), '[]')
                  from public.favorites f where f.user_id = target),
    'playlists', (select coalesce(jsonb_agg(jsonb_build_object(
                    'name', p.name,
                    'songs', (select coalesce(jsonb_agg(s.song_id order by s.added_at), '[]')
                              from public.playlist_songs s where s.playlist_id = p.id)
                  ) order by p.created_at), '[]')
                  from public.playlists p where p.user_id = target));
end $$;

create or replace function public.admin_song_stats() returns jsonb
language plpgsql stable security definer set search_path = '' as $$
begin
  perform public.require_admin('stats');
  return jsonb_build_object(
    'totals', jsonb_build_object(
      'users', (select count(*) from auth.users),
      'favorites', (select count(*) from public.favorites),
      'playlists', (select count(*) from public.playlists),
      'plays', (select coalesce(sum(play_count), 0) from public.recent_plays)),
    'songs', (select coalesce(jsonb_agg(t), '[]') from (
      select song_id,
        sum(fav)::int as favorites, sum(plays)::int as plays,
        sum(listener)::int as listeners, sum(listed)::int as in_playlists
      from (
        select song_id, 1 as fav, 0 as plays, 0 as listener, 0 as listed from public.favorites
        union all select song_id, 0, play_count, 1, 0 from public.recent_plays
        union all select song_id, 0, 0, 0, 1 from public.playlist_songs
      ) x group by song_id) t));
end $$;

create or replace function public.admin_list() returns jsonb
language plpgsql stable security definer set search_path = '' as $$
begin
  perform public.require_admin('admins');
  return (select coalesce(jsonb_agg(a order by a.is_owner desc, a.email), '[]') from public.admins a);
end $$;

-- Add, change or (all three false) remove an admin. Nobody can touch the owner,
-- or grant or take away a permission they don't hold themselves.
create or replace function public.admin_set(
  target text, users boolean, stats boolean, admins boolean) returns void
language plpgsql security definer set search_path = '' as $$
declare
  me public.admins;
  old public.admins;
  mail text := lower(trim(target));
begin
  perform public.require_admin('admins');
  me := public.current_admin();
  select * into old from public.admins a where a.email = mail;
  if mail !~ '^[^@\s]+@[^@\s]+\.[^@\s]+$' then raise exception 'invalid email'; end if;
  if coalesce(old.is_owner, false) then raise exception 'the owner cannot be changed'; end if;
  if (not me.can_users and users is distinct from coalesce(old.can_users, false))
     or (not me.can_stats and stats is distinct from coalesce(old.can_stats, false)) then
    raise exception 'you cannot change a permission you do not have';
  end if;
  if not (users or stats or admins) then
    delete from public.admins a where a.email = mail;
  else
    insert into public.admins (email, can_users, can_stats, can_admins)
    values (mail, users, stats, admins)
    on conflict (email) do update set can_users = excluded.can_users,
      can_stats = excluded.can_stats, can_admins = excluded.can_admins;
  end if;
end $$;

-- Public charts: song ids and totals only, never who listened.
create or replace function public.popular_songs() returns jsonb
language sql stable security definer set search_path = '' as $$
  select coalesce(jsonb_agg(t), '[]') from (
    select song_id, sum(fav)::int as favorites, sum(plays)::int as plays
    from (
      select song_id, 1 as fav, 0 as plays from public.favorites
      union all select song_id, 0, play_count from public.recent_plays
      union all select song_id, 0, plays from public.anon_plays
    ) x group by song_id
    order by sum(fav) desc, sum(plays) desc limit 5000) t
$$;

create or replace function public.recent_songs() returns jsonb
language sql stable security definer set search_path = '' as $$
  select coalesce(jsonb_agg(t order by t.played_at desc), '[]') from (
    select song_id, max(played_at) as played_at
    from (
      select song_id, played_at from public.recent_plays
      union all select song_id, last_played from public.anon_plays
    ) x group by song_id
    order by max(played_at) desc limit 100) t
$$;

revoke execute on function
  public.current_admin(), public.require_admin(text), public.my_admin_access(),
  public.admin_users(), public.admin_user_lists(uuid), public.admin_song_stats(),
  public.admin_list(), public.admin_set(text, boolean, boolean, boolean)
  from public, anon;
revoke execute on function public.current_admin(), public.require_admin(text) from authenticated;
grant execute on function
  public.my_admin_access(), public.admin_users(), public.admin_user_lists(uuid),
  public.admin_song_stats(), public.admin_list(),
  public.admin_set(text, boolean, boolean, boolean)
  to authenticated;
grant usage on schema public to anon;
grant execute on function public.log_play(text) to anon;
grant execute on function public.popular_songs(), public.recent_songs() to anon, authenticated;
