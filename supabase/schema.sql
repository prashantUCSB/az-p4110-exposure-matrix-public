-- ProcessWindowSim — Supabase schema
-- Run once in the Supabase SQL editor for a new project.

-- Saved simulation presets (named parameter sets)
create table if not exists presets (
    id          uuid primary key default gen_random_uuid(),
    name        text not null,
    params      jsonb not null,
    created_at  timestamptz default now()
);

-- Saved experiment sessions (protocol + measurements + fit result)
create table if not exists experiments (
    id           uuid primary key default gen_random_uuid(),
    session_id   uuid not null,        -- browser-local UUID stored in localStorage
    name         text not null,
    goal         text,
    records      jsonb not null,       -- list of ExperimentRecord.as_dict()
    fit_result   jsonb,
    sim_params   jsonb,
    created_at   timestamptz default now(),
    updated_at   timestamptz default now()
);
create index if not exists experiments_session_idx on experiments(session_id);

-- Quiz definitions (created by professor)
create table if not exists quizzes (
    id           uuid primary key,
    title        text not null,
    admin_token  text not null,
    sim_params   jsonb not null,
    questions    jsonb not null,
    created_at   timestamptz default now()
);

-- Student quiz submissions
create table if not exists quiz_submissions (
    id            uuid primary key default gen_random_uuid(),
    quiz_id       uuid not null references quizzes(id) on delete cascade,
    student_name  text not null,
    answers       jsonb not null,
    score         int  not null,
    n_correct     int  not null,
    n_questions   int  not null,
    submitted_at  timestamptz default now()
);
create index if not exists submissions_quiz_idx on quiz_submissions(quiz_id);

-- Row-Level Security
-- presets/experiments: no login system, so the browser talks to Supabase directly
-- with the anon key — open by design, experiments scoped by an unguessable session_id.
alter table presets          enable row level security;
alter table experiments      enable row level security;

create policy "open_read"  on presets          for select using (true);
create policy "open_write" on presets          for insert with check (true);
create policy "open_read"  on experiments      for select using (true);
create policy "open_write" on experiments      for insert with check (true);
create policy "open_update"on experiments      for update using (true);

-- quizzes/quiz_submissions: only ever read/written by the FastAPI backend via the
-- service_role key (api/db.py), which bypasses RLS entirely. The browser never talks
-- to these tables directly. No policies = default deny for the anon/authenticated
-- roles, so the anon key can no longer read admin_token or student submissions
-- straight out of Postgres, and the app's own admin_token check in api/routes/quiz.py
-- (currently disabled — see api/main.py) is the only way in.
alter table quizzes          enable row level security;
alter table quiz_submissions enable row level security;
