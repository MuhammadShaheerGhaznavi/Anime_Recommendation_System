# Anime Recommendation System

Content-based recommendations over **12,955** titles. A Streamlit UI talks to a FastAPI service that runs FAISS vector search and caches results in Redis.

## Architecture

```
Streamlit (port 8501)  →  FastAPI (port 8000)  →  Redis + FAISS index
```

- **FastAPI** (`api.py`): async recommendation API, FAISS cosine search, Redis cache
- **Redis**: O(1) lookups for titles, metadata, and cached recommendation lists
- **Streamlit** (`app.py`): search UI, filters, and detail dialogs

## Run with Docker Compose

```bash
docker compose up --build
```

Then open:

- App: http://localhost:8501
- API docs: http://localhost:8000/docs
- Health: http://localhost:8000/health

Stop with `docker compose down`. Redis data persists in a named volume; to reload titles run:

```bash
FORCE_MIGRATE=1 docker compose run --rm migrate
```

On Windows PowerShell:

```powershell
$env:FORCE_MIGRATE=1; docker compose run --rm migrate
```

## Local run (without Docker)

1. Start Redis on `localhost:6379`
2. `pip install -r requirements-api.txt -r requirements-frontend.txt`
3. `python migrate_to_redis.py`
4. `uvicorn api:app --reload --port 8000`
5. `streamlit run app.py`

## Latency check

With the stack up:

```bash
python benchmark.py
```
