-- 輕日常 (buff_ur_life): accounts' profiles, friends, shared schedules and cloud backup.
-- Run this in Supabase: Dashboard -> SQL Editor -> New query -> paste -> Run.
-- Safe to run again; it also upgrades the earlier version (the one without login).
--
-- Accounts are Supabase Auth email + password users. To let people sign up with a
-- plain user name instead of an email, turn OFF email confirmation:
-- Authentication -> Sign In / Providers -> Email -> "Confirm email".

-- ---------------------------------------------------------------- tables

-- One row per account.
create table if not exists public.profiles (
  id          uuid primary key,
  username    text unique,                             -- the account name; friends add you by it
  name        text not null default '',
  message     text not null default '' check (char_length(message) <= 60),  -- 留言
  milk        integer not null default 0,              -- the milk on a bar (display only for now)
  schedule    jsonb not null default '[]'::jsonb,      -- fixed events (行程) the user shares with friends; never tasks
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

-- Each account's app data (tasks, moods, settings...): the cloud backup.
create table if not exists public.user_data (
  id          uuid primary key references auth.users(id) on delete cascade,
  data        jsonb not null default '{}'::jsonb,
  updated_at  timestamptz not null default now()
);

-- The name friends type to add you: "amy" for amy@buffurlife.app, the whole email otherwise.
create or replace function public.account_name(email text) returns text
  language sql immutable as $$
    select lower(case when email like '%@buffurlife.app' then split_part(email, '@', 1) else email end)
  $$;

-- 大頭貼: a small round PNG (base64) that friends see; at most ~200 KB.
alter table public.profiles add column if not exists avatar text
  check (avatar is null or char_length(avatar) <= 270000);

-- Upgrade: friends were added by a 6-digit 好友 ID before; now by account name.
alter table public.profiles add column if not exists username text;
update public.profiles p set username = public.account_name(u.email)
  from auth.users u where u.id = p.id and p.username is null;
alter table public.profiles drop column if exists code;
create unique index if not exists profiles_username_key on public.profiles (username);

-- Upgrade from the version without login: profiles now belong to real accounts.
-- (Rows made by the earlier device IDs have no account; they and their friendships go.)
delete from public.profiles p where not exists (select 1 from auth.users u where u.id = p.id);
do $$
begin
  if not exists (select 1 from pg_constraint where conname = 'profiles_id_fkey') then
    alter table public.profiles
      add constraint profiles_id_fkey foreign key (id) references auth.users(id) on delete cascade;
  end if;
end $$;

alter table public.profiles enable row level security;
alter table public.friendships enable row level security;
alter table public.user_data enable row level security;

-- 送牛奶 / 小卡片: gifts between friends.
create table if not exists public.gifts (
  id            bigint generated always as identity primary key,
  sender_id     uuid not null references public.profiles(id) on delete cascade,
  recipient_id  uuid not null references public.profiles(id) on delete cascade,
  kind          text not null check (kind in ('milk', 'card')),
  card_color    text check (card_color in ('blue', 'green', 'purple')),
  message       text check (char_length(message) <= 100),
  created_at    timestamptz not null default now(),
  read_at       timestamptz                              -- when the recipient saw it
);
alter table public.gifts enable row level security;

-- ---------------------------------------------------------------- who may do what

-- (the earlier, temporary "anyone" rules)
drop policy if exists "temp: anyone reads profiles" on public.profiles;
drop policy if exists "temp: anyone creates a profile" on public.profiles;
drop policy if exists "temp: anyone updates profiles" on public.profiles;
drop policy if exists "temp: anyone reads friendships" on public.friendships;
drop policy if exists "temp: anyone adds friendships" on public.friendships;
drop policy if exists "temp: anyone removes friendships" on public.friendships;

-- Profiles: signed-in users can read them (to find a friend by account name and see
-- friends' names, 留言 and schedules); each user creates and changes only their own.
drop policy if exists "profiles: signed-in users read" on public.profiles;
create policy "profiles: signed-in users read" on public.profiles
  for select to authenticated using (true);
drop policy if exists "profiles: create your own" on public.profiles;
create policy "profiles: create your own" on public.profiles
  for insert to authenticated
  with check (id = (select auth.uid())
              and username = public.account_name((select auth.jwt() ->> 'email')));
drop policy if exists "profiles: change your own" on public.profiles;
create policy "profiles: change your own" on public.profiles
  for update to authenticated using (id = (select auth.uid()))
  with check (id = (select auth.uid())
              and username = public.account_name((select auth.jwt() ->> 'email')));

-- Friendships: you see, add and remove only the ones you are part of.
drop policy if exists "friendships: yours" on public.friendships;
create policy "friendships: yours" on public.friendships
  for select to authenticated
  using (user_id = (select auth.uid()) or friend_id = (select auth.uid()));
drop policy if exists "friendships: add yours" on public.friendships;
create policy "friendships: add yours" on public.friendships
  for insert to authenticated
  with check (user_id = (select auth.uid()) or friend_id = (select auth.uid()));
drop policy if exists "friendships: remove yours" on public.friendships;
create policy "friendships: remove yours" on public.friendships
  for delete to authenticated
  using (user_id = (select auth.uid()) or friend_id = (select auth.uid()));

-- Cloud backup: only your own.
drop policy if exists "user_data: only yours" on public.user_data;
create policy "user_data: only yours" on public.user_data
  for all to authenticated
  using (id = (select auth.uid())) with check (id = (select auth.uid()));

-- Gifts: you send only as yourself and only to a friend; sender and recipient see
-- them; only the recipient marks them read.
drop policy if exists "gifts: send to a friend" on public.gifts;
create policy "gifts: send to a friend" on public.gifts
  for insert to authenticated
  with check (sender_id = (select auth.uid())
              and exists (select 1 from public.friendships f
                          where f.user_id = sender_id and f.friend_id = recipient_id));
drop policy if exists "gifts: yours" on public.gifts;
create policy "gifts: yours" on public.gifts
  for select to authenticated
  using (sender_id = (select auth.uid()) or recipient_id = (select auth.uid()));
drop policy if exists "gifts: mark yours read" on public.gifts;
create policy "gifts: mark yours read" on public.gifts
  for update to authenticated
  using (recipient_id = (select auth.uid())) with check (recipient_id = (select auth.uid()));

revoke all on public.profiles, public.friendships, public.user_data, public.gifts from anon;
grant usage on schema public to authenticated;
grant select, insert, update on public.profiles to authenticated;
grant select, insert, delete on public.friendships to authenticated;
grant select, insert, update, delete on public.user_data to authenticated;
grant select, insert on public.gifts to authenticated;
grant update (read_at) on public.gifts to authenticated;
