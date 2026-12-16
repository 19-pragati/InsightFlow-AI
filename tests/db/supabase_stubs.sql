-- Minimal stand-ins for the parts of Supabase the migration depends on.
-- Used only by tests/db against a throwaway local PostgreSQL instance.
create role anon nologin;
create role authenticated nologin;
create schema auth;
create schema storage;
grant usage on schema public, auth, storage to anon, authenticated;

create table auth.users (id uuid primary key, email text);
create function auth.uid() returns uuid language sql stable as
  $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
grant execute on function auth.uid() to anon, authenticated;

create table storage.buckets (
  id text primary key, name text, public boolean,
  file_size_limit bigint, allowed_mime_types text[]
);
create table storage.objects (
  id uuid primary key default gen_random_uuid(),
  bucket_id text references storage.buckets (id),
  name text,
  owner uuid
);
create function storage.foldername(name text) returns text[] language sql immutable as
  $$ select (string_to_array(name, '/'))[1:array_length(string_to_array(name, '/'), 1) - 1] $$;
grant execute on function storage.foldername(text) to authenticated;
alter table storage.objects enable row level security;
grant select, insert, update, delete on storage.objects to authenticated;

-- Supabase grants table privileges to anon/authenticated by default; mimic that so the
-- migration's explicit revokes are actually exercised.
alter default privileges in schema public grant all on tables to anon, authenticated;

-- A user who existed before the migration (exercises the backfill).
insert into auth.users values ('00000000-0000-0000-0000-00000000000a', 'early@example.test');

-- Supabase creates this event-trigger function with new projects (automatic RLS on new tables).
-- Stubbed here so migrations that adjust its privileges apply locally as they do on Supabase.
create function public.rls_auto_enable() returns event_trigger language plpgsql security definer
  set search_path = 'pg_catalog' as $$ begin end; $$;
