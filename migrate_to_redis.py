import json
import os
import pickle

import redis


REDIS_HOST = os.getenv("REDIS_HOST", "127.0.0.1")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
FORCE_MIGRATE = os.getenv("FORCE_MIGRATE", "0") == "1"


def load_multi_pickle(filename: str) -> dict:
    result = {}
    with open(filename, "rb") as f:
        while True:
            try:
                result.update(pickle.load(f))
            except EOFError:
                break
    return result


def migrate(
    host: str | None = None,
    port: int | None = None,
    force: bool | None = None,
) -> int:
    host = host or REDIS_HOST
    port = port if port is not None else REDIS_PORT
    force = FORCE_MIGRATE if force is None else force

    r = redis.Redis(host=host, port=port, db=0, decode_responses=True)

    try:
        r.ping()
        print(f"Redis connection successful ({host}:{port})")
    except redis.ConnectionError:
        print("Could not connect to Redis. Ensure Docker or local Redis is running.")
        raise SystemExit(1)

    if not force and r.exists("anime_titles_map"):
        print("Redis already populated; skipping migrate. Set FORCE_MIGRATE=1 to reload.")
        return 0

    df = pickle.load(open("animes.pkl", "rb"))
    gallery_data = load_multi_pickle("anime_gallery.pkl")
    details_data = load_multi_pickle("anime_details.pkl")

    pipe = r.pipeline()
    count = 0
    anime_titles_map = {}

    for row_idx, row in df.iterrows():
        mal_id = int(row["MAL_ID"])
        anime_name = str(row["Name"])
        anime_titles_map[anime_name] = mal_id

        gallery_urls = gallery_data.get(mal_id) or gallery_data.get(str(mal_id)) or []
        item_details = details_data.get(mal_id) or details_data.get(str(mal_id)) or {}

        trailer_dict = item_details.get("trailer") or {}
        trailer_url = trailer_dict.get("url") or trailer_dict.get("embed_url")

        metadata = {
            "mal_id": mal_id,
            "name": anime_name,
            "desc": str(row.get("description", "")),
            "img_url": str(row.get("image", "")),
            "gallery": gallery_urls,
            "score": item_details.get("score"),
            "url": item_details.get("url"),
            "trailer_url": trailer_url,
        }

        pipe.set(f"anime:{mal_id}", json.dumps(metadata))
        pipe.set(f"mal_to_idx:{mal_id}", row_idx)
        pipe.set(f"idx_to_mal:{row_idx}", mal_id)

        count += 1
        if count % 1000 == 0:
            pipe.execute()
            print(f"Migrated {count} titles...")

    pipe.set("anime_titles_map", json.dumps(anime_titles_map))
    pipe.execute()

    print(f"Successfully migrated {count} records to Redis.")
    return count


if __name__ == "__main__":
    migrate()
