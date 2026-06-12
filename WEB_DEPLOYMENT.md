# SpotiFLAC Web Deployment

This repo now contains a web-deployable build:

- Backend: `SpotiFLAC.web.api` FastAPI app for Railway.
- Frontend: `web-frontend` Vite app for Netlify.

## Railway Backend

Deploy the repository root on Railway. Railway will use `Dockerfile` and `railway.json`.

Create a Railway Volume mounted at:

```text
/data/spotiflac
```

Set backend environment variables:

```text
DATA_DIR=/data/spotiflac
CORS_ORIGINS=https://your-netlify-site.netlify.app,http://localhost:5173
TURNSTILE_SECRET_KEY=your-cloudflare-turnstile-secret
TURNSTILE_REQUIRED=true
MAX_TRACKS_PER_JOB=1000
MAX_ACTIVE_JOBS_PER_IP=1
MAX_JOBS_PER_IP_PER_DAY=3
JOB_TTL_HOURS=24
WORKER_CONCURRENCY=1
```

Optional provider variables:

```text
QOBUZ_AUTH_TOKEN=
QOBUZ_LOCAL_API_URL=
```

The backend health check is:

```text
/health
```

## Netlify Frontend

Deploy `web-frontend` as the Netlify base directory.

Build settings:

```text
Build command: npm run build
Publish directory: dist
```

Set frontend environment variables:

```text
VITE_API_BASE_URL=https://your-railway-backend.up.railway.app
```

## Public No-Login Behavior

The app is anonymous and token-protected. Each job receives an unguessable token stored in browser local storage. Users can only inspect, cancel, download, or delete jobs when they still have that token.

Generated ZIP files stay on the Railway volume until the user deletes server files or the 24-hour cleanup endpoint removes expired files.

## Cleanup

Run cleanup daily with Railway Cron or an external scheduler:

```text
POST https://your-railway-backend.up.railway.app/api/cleanup
Header: X-Cleanup-Key: same-value-as-TURNSTILE_SECRET_KEY
```

