# Local: Landing Page + mcatalog (ServiceManager)

Landing (Next.js) lives in this repo at `landing-page/` (copied from `H:\LandingPage`).
Django / Waitress stays at the repo root (`serve.py`, `services/`, …).

## Layout

```
ServiceManager/
  serve.py                 Django Waitress
  services/                Django app
  landing-page/            Next.js ICS Portal (source)
  landing/                 Optional static IIS export later (ops)
  ops/                     Ops IIS + start scripts
```

## First-time setup (Landing)

```powershell
cd H:\WF_Project_Phaze01\WF_Final\ServiceManager\landing-page
copy .env.example .env
# edit .env: keep AD_MOCK=true for local
npm install
npm run db:setup:local
```

## Run both locally (recommended)

Terminal A — Django on 8090:

```powershell
cd H:\WF_Project_Phaze01\WF_Final\ServiceManager
$env:PORT="8090"; $env:HOST="127.0.0.1"; $env:PORT_AUTO="0"
python .\serve.py
```

Terminal B — Landing on 3001 (proxies `/app/*` → `http://127.0.0.1:8090`):

```powershell
cd H:\WF_Project_Phaze01\WF_Final\ServiceManager\landing-page
$env:MCATALOG_ORIGIN="http://127.0.0.1:8090"
npm run dev
```

Or one script:

```powershell
.\ops\scripts\start_local_stack.ps1
```

Open (port **3001** — local Landing is **not** on port 80):

- Landing: http://127.0.0.1:3001/login  
- Same: http://localhost:3001/login  
- Django direct: http://127.0.0.1:8090/app/services/  
- Via Landing rewrite: http://localhost:3001/app/services/

`http://localhost/` or `http://127.0.0.1/` **without :3001** will fail locally
(port 80 needs Admin + optional `ops\scripts\local_port80_to_landing.ps1`).
**Always use `:3001` for local Landing.**

One-command Landing only:

```powershell
cd H:\WF_Project_Phaze01\WF_Final\ServiceManager
powershell -ExecutionPolicy Bypass -File .\ops\scripts\start_landing_local.ps1 -OpenBrowser
```

Verified healthy when Ready:

```powershell
Invoke-WebRequest http://127.0.0.1:3001/login -UseBasicParsing
Invoke-WebRequest http://localhost:3001/login -UseBasicParsing
```

Demo login (AD mock): `admin` / `Admin@123`

## Later on ops

- Landing published on IIS **:80** (standalone build / offline package).
- Django public on **:8081** (IIS ARR → Waitress :8090, or Waitress on 8081).
- Portal service URL for mCatalog stays `/app/services/` (same-origin via IIS).
- Set `MCATALOG_REWRITE=0` on ops Next build if IIS already owns `/app` proxy (avoid double proxy).

See `ops/OPS_LANDING_APP_FA.txt`.
