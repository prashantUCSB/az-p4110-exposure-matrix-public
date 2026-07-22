# Distribution Guide — AZ P4110 / AZ400K Process Window Simulator v2.0.0

This document explains which file to send, how to build it, what recipients need
to do, and what protection each build provides.

---

## Two ways to distribute

### Option A — Web app (recommended for broad sharing)

Deploy once to Railway + Vercel, then share a URL. Recipients need nothing installed —
the app runs in any browser on any OS. See the **Web app** section below for setup.

### Option B — EXE file (Windows only, works offline)

Send a single compiled binary. No browser, no server, no internet required.
Continue reading for EXE build and distribution instructions.

---

## Quick answer: what EXE file to send

**Send this single file:**

```
dist\ProcessWindowSim_secure.exe
```

That is the only file the recipient needs. No Python, no installer, no dependencies.
One double-click launches the full application.

---

## Building the distributable (you do this, once)

### Step 1 — Prerequisites (one-time setup)

You need the project virtual environment with all packages installed:

```bat
cd tcr-exposure-matrix
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\pip install nuitka pyinstaller
```

scikit-learn is included in `requirements.txt` and must be installed before building,
otherwise the GP fitting tab will be missing from the binary.

### Step 2 — Build

Double-click **`build_exe_nuitka.bat`** (or run it from a command prompt).

What happens:
1. Nuitka checks for Zig compiler — downloads it automatically (~50 MB, cached in
   `%LOCALAPPDATA%\nuitka\` for future builds).
2. All Python source files are translated to C, then compiled to native machine code.
3. A single self-contained EXE is written to `dist\ProcessWindowSim_secure.exe`.

**First build:** ~5–10 minutes.  
**Subsequent builds:** ~2–4 minutes (Zig already cached).

### Step 3 — Send the EXE

Copy `dist\ProcessWindowSim_secure.exe` to a shared drive, email attachment,
OneDrive link, or USB stick. That is the only file needed.

---

## What the recipient must do

### System requirements

| Requirement | Details |
|---|---|
| Operating system | Windows 10 or Windows 11 (64-bit) |
| Display | 1500 × 880 px minimum (the window is resizable) |
| RAM | 4 GB or more recommended |
| Microsoft Visual C++ Redistributable 2015–2022 | Pre-installed on virtually all Windows PCs. If missing: download from `https://aka.ms/vs/17/release/vc_redist.x64.exe` (free, 15 MB, safe) |
| Python | **NOT required** — everything is bundled |
| Internet | **NOT required** after installation |

### Steps for the recipient

1. **Receive** `ProcessWindowSim_secure.exe` (one file, ~100–130 MB).
2. **Save** it anywhere — Desktop, Documents, a lab shared drive. No installer needed.
3. **Run** by double-clicking. Windows Defender SmartScreen may show a blue warning
   on first launch ("Windows protected your PC"). This happens for any EXE that
   hasn't yet built a reputation with Microsoft.
   - Click **"More info"** → **"Run anyway"**.
   - This only appears once per machine.
4. The simulator opens immediately. No setup, no activation, no network call.

### If antivirus flags the file

Some antivirus products flag Nuitka-compiled binaries as "suspicious" because they
are unusual native binaries with no known publisher signature. This is a false positive.

To resolve: add an exclusion for `ProcessWindowSim_secure.exe` in your AV settings,
or have your IT department whitelist it by hash. The source code is in this repository
and can be audited at any time.

---

## Protection levels explained

### `ProcessWindowSim_secure.exe` (Nuitka — recommended)

| Property | Detail |
|---|---|
| What is inside | Native x86-64 machine code compiled from C, generated from Python |
| Source files distributed? | **No** — not present anywhere in the binary |
| Can Python decompilers read it? | **No** — `pyinstxtractor`, `decompile3`, `pycdc` produce nothing useful |
| Can a skilled reverse engineer read it? | Theoretically yes, using IDA Pro or Ghidra at the assembly level — same as any commercial compiled software |
| Protection equivalent to | A compiled C or C++ application |
| On-disk footprint | Single file, no installation directory, no registry entries |

### `ProcessWindowSim.exe` (PyInstaller — standard)

| Property | Detail |
|---|---|
| What is inside | ZIP archive containing `.pyc` bytecode + Python runtime |
| Source files distributed? | **No** `.py` files |
| Can Python decompilers read it? | **Yes** — `pyinstxtractor` + `pycdc` can recover ~90% of readable source in ~5 minutes |
| Use when | You need a faster build and don't care about IP protection (internal lab use only) |

---

## Version history of build scripts

| Version | Date | Notes |
|---|---|---|
| v1.0.0 | 2026-06-05 | Initial build scripts; PyInstaller + Nuitka |
| v2.0.0 | 2026-06-22 | Added new modules: `analysis_panels`, `experiment_engine`, `experiment_tab`, `pdf_report`, `quiz_mode`, `sklearn` (GP fitting) |

---

## Rebuilding after source changes

Any time you modify source files and want to redistribute:

1. Run `build_exe_nuitka.bat` again.
2. Replace the old EXE with the new `dist\ProcessWindowSim_secure.exe`.
3. Recipients on existing machines just swap the file — nothing else changes.

---

## Troubleshooting builds

| Symptom | Fix |
|---|---|
| `ERROR: .venv not found` | Run `python -m venv .venv` then `pip install -r requirements.txt` |
| `ModuleNotFoundError: sklearn` at runtime | Add `--include-package=sklearn` is already in the bat; ensure scikit-learn is installed in `.venv` before building |
| `ModuleNotFoundError: mpl_toolkits` at runtime | Add `--include-package=mpl_toolkits` to the Nuitka command in `build_exe_nuitka.bat` |
| SmartScreen blocks launch | Click "More info" → "Run anyway" (first launch only) |
| AV quarantines the file | Add file exclusion or contact IT; this is a known false positive for Nuitka binaries |
| App crashes on startup | Run from a command prompt to see the error; report back with the traceback |

---

## Web app

The web app lets anyone use the simulator in a browser — no download, no Windows
requirement. Deploy it once; recipients just open a URL.

### Services required (all free tiers sufficient for lab use)

| Service | Purpose | Free tier |
|---|---|---|
| Supabase | PostgreSQL database (presets, experiments, quizzes) | 500 MB, unlimited requests |
| Railway | FastAPI backend (Docker container) | $5–7/month |
| Vercel | Next.js frontend (auto-deploy from git) | Free |

### One-time setup

**1. Supabase**
1. Create a new project at supabase.com.
2. In the SQL editor, paste and run the contents of `supabase/schema.sql`.
3. Copy the **Project URL** and **service role key** from Project Settings → API.

**2. Railway**
1. New project → "Deploy from GitHub repo" → select this repo.
2. Set root directory = `/` (repo root); start command = `uvicorn api.main:app --host 0.0.0.0 --port 8000`.
3. Add environment variables from `api/.env.example`:
   - `SUPABASE_URL` — your Supabase project URL
   - `SUPABASE_SERVICE_KEY` — service role key
   - `CORS_ORIGINS` — your Vercel URL (e.g. `https://your-app.vercel.app`)
4. Railway builds from `api/Dockerfile` automatically.

**3. Vercel**
1. New project → import from GitHub.
2. Set root directory = `web/`.
3. Add environment variables:
   - `NEXT_PUBLIC_API_URL` — your Railway URL (e.g. `https://something.railway.app`)
   - `NEXT_PUBLIC_SUPABASE_URL` — Supabase project URL
   - `NEXT_PUBLIC_SUPABASE_ANON_KEY` — Supabase anon key (public, not service role)
4. Deploy. All future `git push` to master auto-deploys both Railway and Vercel.

### Running locally (development)

**Terminal 1 — FastAPI:**
```bat
.venv\Scripts\pip install fastapi uvicorn[standard] python-multipart supabase
uvicorn api.main:app --reload
```
API available at `http://localhost:8000`. Swagger docs at `/docs`.

**Terminal 2 — Next.js:**
```bat
cd web
npm install
copy .env.local.example .env.local
rem Edit .env.local: set NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev
```
Frontend at `http://localhost:3000`.

### What recipients do

Nothing. Open the URL in any browser on any device. No download, no install.

### Updating after source changes

```bash
git push origin master
```
Railway and Vercel auto-deploy within ~2 minutes.
