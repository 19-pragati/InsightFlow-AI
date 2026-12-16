-- InsightFlow AI: initial schema, RLS and private storage.
-- Single-user workspaces (MVP). Every user-owned row carries workspace_id;
-- every policy checks that the workspace belongs to auth.uid().

-- 1. Helpers -----------------------------------------------------------------

create or replace function public.set_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at := now();
  return new;
end;
$$;

-- 2. Tables ------------------------------------------------------------------

create table public.workspaces (
  id          uuid primary key default gen_random_uuid(),
  owner_id    uuid not null references auth.users (id) on delete cascade,
  name        text not null default 'My workspace'
              check (char_length(name) between 1 and 100),
  settings    jsonb not null default '{"currency": "INR", "date_format": "DD/MM/YYYY"}'::jsonb
              check (jsonb_typeof(settings) = 'object'),
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now(),
  constraint workspaces_one_per_owner unique (owner_id)
);

create table public.datasets (
  id                 uuid primary key default gen_random_uuid(),
  workspace_id       uuid not null references public.workspaces (id) on delete cascade,
  name               text not null check (char_length(name) between 1 and 200),
  original_filename  text not null check (char_length(original_filename) between 1 and 255),
  file_type          text not null check (file_type in ('csv', 'xlsx')),
  sheet_name         text check (sheet_name is null or char_length(sheet_name) <= 31),
  storage_path       text not null unique,
  file_size_bytes    bigint not null check (file_size_bytes > 0),
  row_count          integer not null check (row_count >= 0),
  column_count       integer not null check (column_count >= 0),
  template_id        text not null default 'general' check (template_id ~ '^[a-z][a-z0-9_]{0,39}$'),
  settings           jsonb not null default '{}'::jsonb check (jsonb_typeof(settings) = 'object'),
  status             text not null default 'ready' check (status in ('uploading', 'ready', 'error')),
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now(),
  -- target for composite foreign keys, so child rows cannot point at another workspace's dataset
  constraint datasets_id_workspace_key unique (id, workspace_id),
  constraint datasets_storage_path_in_workspace
    check (storage_path like workspace_id::text || '/' || id::text || '/%')
);

create table public.dataset_columns (
  id               uuid primary key default gen_random_uuid(),
  dataset_id       uuid not null,
  workspace_id     uuid not null,
  position         integer not null check (position >= 0),
  column_name      text not null check (char_length(column_name) between 1 and 255),
  original_label   text not null,
  detected_type    text not null check (detected_type in
                   ('integer', 'decimal', 'currency', 'percentage', 'datetime',
                    'boolean', 'categorical', 'identifier', 'text', 'empty')),
  type_confidence  numeric(4, 3) not null check (type_confidence between 0 and 1),
  semantic_role    text check (semantic_role is null or semantic_role ~ '^[a-z][a-z0-9_]{0,59}$'),
  role_confidence  numeric(4, 3) check (role_confidence is null or role_confidence between 0 and 1),
  role_confirmed   boolean not null default false,
  profile          jsonb not null default '{}'::jsonb check (jsonb_typeof(profile) = 'object'),
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  constraint dataset_columns_dataset_fk foreign key (dataset_id, workspace_id)
    references public.datasets (id, workspace_id) on delete cascade,
  constraint dataset_columns_position_key unique (dataset_id, position),
  constraint dataset_columns_name_key unique (dataset_id, column_name),
  constraint dataset_columns_confirmed_has_role check (not role_confirmed or semantic_role is not null)
);

create table public.cleaning_steps (
  id            uuid primary key default gen_random_uuid(),
  dataset_id    uuid not null,
  workspace_id  uuid not null,
  step_order    integer not null check (step_order >= 1),
  operation     text not null check (operation in
                ('drop_duplicates', 'drop_missing', 'fill_missing', 'cast_type',
                 'trim_text', 'normalize_case', 'remove_outliers', 'rename_column', 'drop_column')),
  params        jsonb not null default '{}'::jsonb check (jsonb_typeof(params) = 'object'),
  is_active     boolean not null default true,
  rows_before   integer check (rows_before >= 0),
  rows_after    integer check (rows_after >= 0),
  created_at    timestamptz not null default now(),
  constraint cleaning_steps_dataset_fk foreign key (dataset_id, workspace_id)
    references public.datasets (id, workspace_id) on delete cascade,
  constraint cleaning_steps_order_key unique (dataset_id, step_order)
);

create table public.saved_analyses (
  id             uuid primary key default gen_random_uuid(),
  dataset_id     uuid not null,
  workspace_id   uuid not null,
  name           text not null check (char_length(name) between 1 and 200),
  source         text not null check (source in ('builder', 'question', 'dashboard')),
  question_text  text check (question_text is null or char_length(question_text) <= 500),
  query_spec     jsonb not null check (jsonb_typeof(query_spec) = 'object'),
  chart_spec     jsonb not null default '{}'::jsonb check (jsonb_typeof(chart_spec) = 'object'),
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now(),
  constraint saved_analyses_dataset_fk foreign key (dataset_id, workspace_id)
    references public.datasets (id, workspace_id) on delete cascade
);

create table public.report_exports (
  id            uuid primary key default gen_random_uuid(),
  dataset_id    uuid not null,
  workspace_id  uuid not null,
  title         text not null check (char_length(title) between 1 and 200),
  format        text not null check (format in ('xlsx', 'html', 'csv')),
  created_at    timestamptz not null default now(),
  constraint report_exports_dataset_fk foreign key (dataset_id, workspace_id)
    references public.datasets (id, workspace_id) on delete cascade
);

-- 3. Indexes (list queries + composite foreign keys) -------------------------

create index datasets_workspace_created_idx       on public.datasets (workspace_id, created_at desc);
create index dataset_columns_dataset_ws_idx       on public.dataset_columns (dataset_id, workspace_id);
create index dataset_columns_workspace_idx        on public.dataset_columns (workspace_id);
create index cleaning_steps_dataset_ws_idx        on public.cleaning_steps (dataset_id, workspace_id);
create index cleaning_steps_workspace_idx         on public.cleaning_steps (workspace_id);
create index saved_analyses_dataset_ws_idx        on public.saved_analyses (dataset_id, workspace_id);
create index saved_analyses_workspace_created_idx on public.saved_analyses (workspace_id, created_at desc);
create index report_exports_dataset_ws_idx        on public.report_exports (dataset_id, workspace_id);
create index report_exports_workspace_created_idx on public.report_exports (workspace_id, created_at desc);

-- 4. updated_at triggers -----------------------------------------------------

create trigger workspaces_set_updated_at      before update on public.workspaces
  for each row execute function public.set_updated_at();
create trigger datasets_set_updated_at        before update on public.datasets
  for each row execute function public.set_updated_at();
create trigger dataset_columns_set_updated_at before update on public.dataset_columns
  for each row execute function public.set_updated_at();
create trigger saved_analyses_set_updated_at  before update on public.saved_analyses
  for each row execute function public.set_updated_at();

-- 5. Personal workspace on sign-up ------------------------------------------

create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  insert into public.workspaces (owner_id) values (new.id)
  on conflict (owner_id) do nothing;
  return new;
end;
$$;

revoke all on function public.handle_new_user() from public, anon, authenticated;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

-- Backfill: any user who signed up before this migration gets a workspace too.
insert into public.workspaces (owner_id)
select u.id from auth.users u
on conflict (owner_id) do nothing;

-- 6. Privileges: nothing for anon, CRUD for signed-in users (RLS decides rows)

revoke all on public.workspaces, public.datasets, public.dataset_columns,
              public.cleaning_steps, public.saved_analyses, public.report_exports
  from anon, authenticated;

grant select, update                 on public.workspaces      to authenticated;
grant select, insert, update, delete on public.datasets        to authenticated;
grant select, insert, update, delete on public.dataset_columns to authenticated;
grant select, insert, update, delete on public.cleaning_steps  to authenticated;
grant select, insert, update, delete on public.saved_analyses  to authenticated;
grant select, insert, delete         on public.report_exports  to authenticated;

-- 7. Row Level Security ------------------------------------------------------

alter table public.workspaces      enable row level security;
alter table public.datasets        enable row level security;
alter table public.dataset_columns enable row level security;
alter table public.cleaning_steps  enable row level security;
alter table public.saved_analyses  enable row level security;
alter table public.report_exports  enable row level security;

-- workspaces: owner reads and renames; rows are created only by the sign-up trigger.
create policy workspaces_select_own on public.workspaces
  for select to authenticated using (owner_id = (select auth.uid()));
create policy workspaces_update_own on public.workspaces
  for update to authenticated
  using (owner_id = (select auth.uid()))
  with check (owner_id = (select auth.uid()));

-- Child tables: the row's workspace must be owned by the caller, for reads and writes.
-- (select ...) wrappers let Postgres evaluate the lookup once per statement.
create policy datasets_select_own on public.datasets for select to authenticated
  using (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())));
create policy datasets_insert_own on public.datasets for insert to authenticated
  with check (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())));
create policy datasets_update_own on public.datasets for update to authenticated
  using (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())))
  with check (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())));
create policy datasets_delete_own on public.datasets for delete to authenticated
  using (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())));

create policy dataset_columns_select_own on public.dataset_columns for select to authenticated
  using (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())));
create policy dataset_columns_insert_own on public.dataset_columns for insert to authenticated
  with check (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())));
create policy dataset_columns_update_own on public.dataset_columns for update to authenticated
  using (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())))
  with check (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())));
create policy dataset_columns_delete_own on public.dataset_columns for delete to authenticated
  using (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())));

create policy cleaning_steps_select_own on public.cleaning_steps for select to authenticated
  using (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())));
create policy cleaning_steps_insert_own on public.cleaning_steps for insert to authenticated
  with check (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())));
create policy cleaning_steps_update_own on public.cleaning_steps for update to authenticated
  using (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())))
  with check (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())));
create policy cleaning_steps_delete_own on public.cleaning_steps for delete to authenticated
  using (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())));

create policy saved_analyses_select_own on public.saved_analyses for select to authenticated
  using (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())));
create policy saved_analyses_insert_own on public.saved_analyses for insert to authenticated
  with check (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())));
create policy saved_analyses_update_own on public.saved_analyses for update to authenticated
  using (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())))
  with check (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())));
create policy saved_analyses_delete_own on public.saved_analyses for delete to authenticated
  using (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())));

create policy report_exports_select_own on public.report_exports for select to authenticated
  using (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())));
create policy report_exports_insert_own on public.report_exports for insert to authenticated
  with check (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())));
create policy report_exports_delete_own on public.report_exports for delete to authenticated
  using (workspace_id in (select w.id from public.workspaces w where w.owner_id = (select auth.uid())));

-- 8. Private storage ---------------------------------------------------------
-- Path: {workspace_id}/{dataset_id}/original.{csv|xlsx}

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values (
  'datasets', 'datasets', false, 10485760,
  array['text/csv', 'text/plain', 'application/vnd.ms-excel',
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'application/octet-stream']
)
on conflict (id) do nothing;

create policy datasets_bucket_select_own on storage.objects for select to authenticated
  using (bucket_id = 'datasets'
         and (storage.foldername(name))[1] in
             (select w.id::text from public.workspaces w where w.owner_id = (select auth.uid())));
create policy datasets_bucket_insert_own on storage.objects for insert to authenticated
  with check (bucket_id = 'datasets'
         and (storage.foldername(name))[1] in
             (select w.id::text from public.workspaces w where w.owner_id = (select auth.uid())));
create policy datasets_bucket_update_own on storage.objects for update to authenticated
  using (bucket_id = 'datasets'
         and (storage.foldername(name))[1] in
             (select w.id::text from public.workspaces w where w.owner_id = (select auth.uid())))
  with check (bucket_id = 'datasets'
         and (storage.foldername(name))[1] in
             (select w.id::text from public.workspaces w where w.owner_id = (select auth.uid())));
create policy datasets_bucket_delete_own on storage.objects for delete to authenticated
  using (bucket_id = 'datasets'
         and (storage.foldername(name))[1] in
             (select w.id::text from public.workspaces w where w.owner_id = (select auth.uid())));
