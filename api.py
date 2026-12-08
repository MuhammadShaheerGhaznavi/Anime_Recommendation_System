from contextlib import asynccontextmanager
import asyncio
import json
import os
import time
from typing import Optional

import faiss
import redis.asyncio as redis
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
INDEX_PATH = os.getenv("INDEX_PATH", "anime_vector.index")
CACHE_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", "86400"))


def get_redis(request: Request) -> redis.Redis:
    return request.app.state.redis


def get_index(request: Request) -> faiss.Index:
    return request.app.state.index


def _search_neighbors(index: faiss.Index, row_idx: int, fetch_count: int) -> list[int]:
    query = index.reconstruct(row_idx).reshape(1, -1).astype("float32")
    _, ids = index.search(query, fetch_count)
    return [int(i) for i in ids[0] if i != row_idx and i != -1]


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not os.path.exists(INDEX_PATH):
        raise FileNotFoundError(f"FAISS index not found at {INDEX_PATH}")

    pool = redis.ConnectionPool(
        host=REDIS_HOST,
        port=REDIS_PORT,
        db=0,
        decode_responses=True,
        max_connections=50,
    )
    app.state.redis = redis.Redis(connection_pool=pool)
    app.state.index = faiss.read_index(INDEX_PATH)

    for attempt in range(30):
        try:
            await app.state.redis.ping()
            break
        except Exception:
            if attempt == 29:
                raise RuntimeError(f"Could not connect to Redis at {REDIS_HOST}:{REDIS_PORT}")
            await asyncio.sleep(1)

    yield

    await app.state.redis.aclose()
    await pool.aclose()
    del app.state.index


app = FastAPI(title="Anime Recommendation API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AnimeResponse(BaseModel):
    mal: int
    name: str = "NULL"
    desc: str = "NULL"
    img_url: str = "NULL"


class AnimeDetailResponse(BaseModel):
    mal_id: int
    name: str = "Unknown"
    desc: str = ""
    img_url: str = ""
    score: Optional[float] = None
    mal_url: Optional[str] = None
    gallery: list[str] = []


@app.get("/health")
async def health(
    r: redis.Redis = Depends(get_redis),
    index: faiss.Index = Depends(get_index),
) -> dict:
    await r.ping()
    return {"status": "ok", "titles": int(index.ntotal), "redis": "ok"}


@app.get("/animes", response_model=dict[str, int])
async def get_anime_list(r: redis.Redis = Depends(get_redis)) -> dict[str, int]:
    cached_map = await r.get("anime_titles_map")
    if cached_map:
        return json.loads(cached_map)

    raise HTTPException(status_code=404, detail="Anime titles mapping not found.")


@app.get("/anime/{mal_id}", response_model=AnimeDetailResponse)
async def get_anime_details(
    mal_id: int,
    r: redis.Redis = Depends(get_redis),
) -> AnimeDetailResponse:
    raw_meta = await r.get(f"anime:{mal_id}")
    if not raw_meta:
        raise HTTPException(status_code=404, detail="Anime details not found")

    meta = json.loads(raw_meta)
    return AnimeDetailResponse(
        mal_id=int(meta.get("mal_id", mal_id)),
        name=meta.get("name", "Unknown"),
        desc=meta.get("desc", ""),
        img_url=meta.get("img_url", ""),
        score=meta.get("score"),
        mal_url=meta.get("url"),
        gallery=meta.get("gallery", []),
    )


@app.get("/show_recommendations", response_model=list[AnimeResponse])
async def recommend(
    mal_id: int,
    response: Response,
    k: int = 10,
    min_rating: float = 0.0,
    no_same: bool = False,
    r: redis.Redis = Depends(get_redis),
    index: faiss.Index = Depends(get_index),
) -> list[AnimeResponse]:
    started = time.perf_counter()
    cache_key = f"cache:recs:{mal_id}:{k}:{min_rating}:{no_same}"
    cached_recs = await r.get(cache_key)
    if cached_recs:
        response.headers["X-Cache"] = "HIT"
        response.headers["X-Process-Time-Ms"] = f"{(time.perf_counter() - started) * 1000:.2f}"
        return [AnimeResponse(**item) for item in json.loads(cached_recs)]

    row_idx = await r.get(f"mal_to_idx:{mal_id}")
    if not row_idx:
        raise HTTPException(status_code=404, detail="MAL ID not in dataset")
    row_idx = int(row_idx)

    fetch_count = max(k * 4, 50)
    neighbor_indices = await asyncio.to_thread(_search_neighbors, index, row_idx, fetch_count)
    if not neighbor_indices:
        response.headers["X-Cache"] = "MISS"
        response.headers["X-Process-Time-Ms"] = f"{(time.perf_counter() - started) * 1000:.2f}"
        return []

    target_raw_meta = await r.get(f"anime:{mal_id}")
    target_name = json.loads(target_raw_meta).get("name", "").lower() if target_raw_meta else ""

    idx_keys = [f"idx_to_mal:{i}" for i in neighbor_indices]
    fetched_mal_ids = await r.mget(idx_keys)

    meta_keys = [f"anime:{mal}" for mal in fetched_mal_ids if mal]
    if not meta_keys:
        response.headers["X-Cache"] = "MISS"
        response.headers["X-Process-Time-Ms"] = f"{(time.perf_counter() - started) * 1000:.2f}"
        return []
    raw_metas = await r.mget(meta_keys)

    recs: list[AnimeResponse] = []
    for raw_meta in raw_metas:
        if not raw_meta or len(recs) >= k:
            continue
        meta = json.loads(raw_meta)
        rec_name = meta.get("name", "")
        rec_score = meta.get("score")

        if min_rating > 0.0 and (rec_score is None or rec_score < min_rating):
            continue
        if no_same and target_name and (
            target_name in rec_name.lower() or rec_name.lower() in target_name
        ):
            continue
        recs.append(
            AnimeResponse(
                mal=int(meta.get("mal_id", -1)),
                name=rec_name,
                desc=meta.get("desc", ""),
                img_url=meta.get("img_url", ""),
            )
        )

    await r.setex(cache_key, CACHE_TTL_SECONDS, json.dumps([rec.model_dump() for rec in recs]))
    response.headers["X-Cache"] = "MISS"
    response.headers["X-Process-Time-Ms"] = f"{(time.perf_counter() - started) * 1000:.2f}"
    return recs
