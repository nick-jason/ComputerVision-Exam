-- LiveComputerVision -- Supabase schema (Stages 1-3)
-- Run this once in the Supabase dashboard: SQL Editor -> New query -> paste -> Run.
-- Afterwards the FastAPI server connects with the service role (bypasses RLS);
-- the browser never talks to Supabase directly. Accounts are seeded by the
-- server on startup from .env (LCV_OWNER_* / LCV_SHOWCASE_*), not here.

-- ---------------------------------------------------------------- users/sessions
create table if not exists public.users (
    id uuid primary key default gen_random_uuid(),
    username text not null unique,
    password_hash text not null,
    role text not null check (role in ('owner', 'showcase')),
    enabled boolean not null default true,
    created_at timestamptz not null default now()
);

create table if not exists public.sessions (
    token_hash text primary key,
    user_id uuid not null references public.users(id) on delete cascade,
    expires_at timestamptz not null,
    created_at timestamptz not null default now()
);

create index if not exists sessions_expires_idx on public.sessions (expires_at);

-- ---------------------------------------------------------------- events (Stage 2)
create table if not exists public.events (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references public.users(id) on delete cascade,
    track_id integer not null,
    behavior text not null,
    confidence double precision,
    duration_s double precision,
    bbox jsonb,
    started_at timestamptz not null,
    ended_at timestamptz,
    snapshot_path text not null default '',
    clip_path text not null default '',
    snapshot_storage_path text not null default '',
    clip_storage_path text not null default '',
    suspicious_score integer not null default 0,
    created_at timestamptz not null default now()
);

-- For databases created before suspicious_score existed.
alter table public.events add column if not exists suspicious_score integer not null default 0;
-- Seat name and suspicious reason.
alter table public.events add column if not exists meta jsonb;

create unique index if not exists events_user_started_track_behavior_idx
    on public.events (user_id, started_at, track_id, behavior);

create index if not exists events_user_started_idx
    on public.events (user_id, started_at desc);

-- ------------------------------------------------------- offline video analysis
create table if not exists public.analysis_jobs (
    id uuid primary key,
    user_id uuid not null references public.users(id) on delete cascade,
    filename text not null default '',
    status text not null default 'queued',
    progress integer not null default 0,
    error text not null default '',
    summary jsonb,
    storage_path text not null default '',
    output_storage_path text not null default '',
    created_at timestamptz not null default now(),
    started_at timestamptz,
    finished_at timestamptz
);

alter table public.analysis_jobs add column if not exists storage_path text not null default '';
alter table public.analysis_jobs add column if not exists output_storage_path text not null default '';
alter table public.events add column if not exists job_id uuid references public.analysis_jobs(id) on delete set null;
alter table public.events add column if not exists source text not null default 'live';

-- ---------------------------------------------------------------- lock everything down
-- RLS on, no public policies: only the service role (your backend) can access.
alter table public.users enable row level security;
alter table public.sessions enable row level security;
alter table public.events enable row level security;
alter table public.analysis_jobs enable row level security;

revoke all on public.users, public.sessions, public.events, public.analysis_jobs from anon, authenticated;

-- ---------------------------------------------------------------- storage bucket (Stage 3)
insert into storage.buckets (id, name, public)
values ('event-media', 'event-media', false)
on conflict (id) do nothing;
