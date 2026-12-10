-- 輕日常 (buff_ur_life): friends and shared schedules.
-- Run this once in Supabase: Dashboard -> SQL Editor -> New query -> paste -> Run.
-- It is safe to run again (it only creates what is missing).

-- One row per app user (per device until login exists).
create table if not exists public.profiles (
  id          uuid primary key,                       -- made by the app
  code        text not null unique check (code ~ '^[0-9]{6}$'),  -- the 6-digit 好友 ID
  name        text not null default '',
  message     text not null default '' check (char_length(message) <= 60),  -- 留言
  milk        integer not null default 0,              -- the milk on a bar (display only for now)
  schedule    jsonb not null default '[]'::jsonb,      -- fixed events + scheduled tasks, shared with friends
  updated_at  timestamptz not null default now()
);

-- Friendships are stored both ways (A->B and B->A) so each side can list its friends.
create table if not exists public.friendships (
  user_id    uuid not null references public.profiles(id) on delete cascade,
  friend_id  uuid not null references public.profiles(id) on delete cascade,
  created_at timestamptz not null default now(),
  primary key (user_id, friend_id),
  check (user_id <> friend_id)
);

alter table public.profiles enable row level security;
alter table public.friendships enable row level security;

-- ===================================================================================
-- TEMPORARY POLICIES -- there is no login yet, so the app talks to the database with
-- the publishable key only (role "anon"). These let anyone holding that key read and
-- write profiles and friendships. Once login (Supabase Auth) is added, replace them
-- with policies based on auth.uid(), e.g. "update only your own profile".
-- ===================================================================================
drop policy if exists "temp: anyone reads profiles" on public.profiles;
create policy "temp: anyone reads profiles" on public.profiles
  for select to anon, authenticated using (true);

drop policy if exists "temp: anyone creates a profile" on public.profiles;
create policy "temp: anyone creates a profile" on public.profiles
  for insert to anon, authenticated with check (true);

drop policy if exists "temp: anyone updates profiles" on public.profiles;
create policy "temp: anyone updates profiles" on public.profiles
  for update to anon, authenticated using (true) with check (true);

drop policy if exists "temp: anyone reads friendships" on public.friendships;
create policy "temp: anyone reads friendships" on public.friendships
  for select to anon, authenticated using (true);

drop policy if exists "temp: anyone adds friendships" on public.friendships;
create policy "temp: anyone adds friendships" on public.friendships
  for insert to anon, authenticated with check (true);

drop policy if exists "temp: anyone removes friendships" on public.friendships;
create policy "temp: anyone removes friendships" on public.friendships
  for delete to anon, authenticated using (true);

grant usage on schema public to anon, authenticated;
grant select, insert, update on public.profiles to anon, authenticated;
grant select, insert, delete on public.friendships to anon, authenticated;
