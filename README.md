# Anime Recommendation System

Content-based recommendations over **12,955** titles. A Streamlit UI talks to a FastAPI service that runs FAISS vector search and caches results in Redis.

## Architecture

```
Streamlit (port 8501)  →  FastAPI (port 8000)  →  Redis + FAISS index
```

- **FastAPI** (`api.py`): async recommendation API, FAISS cosine search, Redis cache
- **Redis**: O(1) lookups for titles, metadata, and cached recommendation lists
- **Streamlit** (`app.py`): search UI, filters, and detail dialogs

## Cloning

These four files ship with the repo and are what Docker copies into the API image:

| File | What it is |
|---|---|
| `animes.pkl` | 12,955 titles (name, synopsis, poster) |
| `anime_vector.index` | 384-d FAISS index (`IndexFlatIP`, MiniLM embeddings) |
| `anime_details.pkl` | Extra MAL metadata (score, URL, trailer) |
| `anime_gallery.pkl` | Extra poster/gallery URLs |

On first `docker compose up`, a one-shot **migrate** container loads those pickles into Redis. After that, the API only reads Redis + the FAISS index.

## Run with Docker Compose

Needs [Docker Desktop](https://docs.docker.com/get-docker/) (or Docker Engine + Compose).

```bash
git clone <your-repo-url>
cd <repo>
docker compose up --build
```

Then open:

- App: http://localhost:8501
- API docs: http://localhost:8000/docs
- Health: http://localhost:8000/health

Stop with `docker compose down`. Redis data persists in a named volume; to reload titles from the pickles:

```bash
FORCE_MIGRATE=1 docker compose run --rm migrate
```

On Windows PowerShell:

```powershell
$env:FORCE_MIGRATE=1; docker compose run --rm migrate
```

## Local run (without Docker)

1. Start Redis on `localhost:6379` (or leave the Compose Redis service running)
2. `pip install -r requirements-api.txt -r requirements-frontend.txt`  
   (or `uv run` with those packages installed)
3. `python migrate_to_redis.py`
4. `uvicorn api:app --reload --port 8000`
5. `streamlit run app.py`

## Regenerating the data (optional, slow)

Only needed if you want to rebuild embeddings or re-fetch MAL metadata. The running app does not use this path.

1. Download the [Kaggle 2020 anime dataset](https://www.kaggle.com/datasets/hernan4444/anime-recommendation-database-2020)
2. `JupyterCode.ipynb` — clean and merge titles
3. `faiss.ipynb` — embed synopses with `all-MiniLM-L6-v2` and write `anime_vector.index`
4. `script.py` — call the Jikan API for details/galleries (rate-limited, takes hours)... this is for improved user experience and performance gains - we dont want to wait for MAL to respond to our HTTP requests
5. `python migrate_to_redis.py` — load the new pickles into Redis
