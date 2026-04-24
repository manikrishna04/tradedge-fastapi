# tradedge-fastapi

Production-oriented FastAPI microservice for the TradEdge `xflow` frontend. This service ports the Xflow-facing API behavior currently implemented in `xflow/src/app/api/xflow/*` into a standalone backend.

## What is included

- FastAPI app with CORS, docs, health endpoint, and structured route layout
- All `xflow` frontend-backed endpoints under `/api/xflow/*`
- Shared Xflow client with centralized auth/error handling
- Connected-user onboarding, partner, receivable, FX quote, payout, upload, treasury, and status flows
- Dockerfile, `.env.example`, `requirements.txt`, `pyproject.toml`, and smoke tests

## Project structure

```text
tradedge-fastapi/
  app/
    api/routes/
    constants/
    core/
    schemas/
    services/
    main.py
  tests/
  .env.example
  Dockerfile
  pyproject.toml
  requirements.txt
```

## Required configuration

Create a local `.env` from `.env.example` and set:

- `XFLOW_SECRET_KEY`
- `XFLOW_PARENT_ACCOUNT_ID` or `XFLOW_PLATFORM_ACCOUNT_ID`
- `XFLOW_API_BASE` if you are not using the default Xflow base URL
- `CORS_ORIGINS` for the frontend hosts that should call this service

## Run locally

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Docs:

- `http://localhost:8000/docs`
- `http://localhost:8000/redoc`

## Frontend integration note

The current Next.js app still calls its local proxy routes at `/api/xflow/*`. To fully switch to this microservice in production, you will typically do one of these next:

1. Point the frontend proxy routes to this service.
2. Add a reverse proxy/rewrite so `/api/xflow/*` resolves to `tradedge-fastapi`.
3. Replace the frontend proxy calls with direct calls to this service if your auth/CORS model allows it.

## Tests

```bash
pytest
```
