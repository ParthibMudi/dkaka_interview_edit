import os
import random
import requests


GIPHY_BASE_URL = "https://api.giphy.com/v1/stickers/search"
MAX_QUERY_WORDS = 4   # GIPHY 414s on long queries


def search_giphy(search_term: str, limit: int = 10) -> list[dict]:
    """
    Search GIPHY and return up to `limit` results.
    Query is capped at MAX_QUERY_WORDS words to avoid 414 URI Too Long.
    """
    api_key = os.environ.get("GIPHY_API_KEY")
    if not api_key:
        raise EnvironmentError("GIPHY_API_KEY environment variable not set")

    # Truncate to avoid 414
    short_term = " ".join(search_term.split()[:MAX_QUERY_WORDS])

    params = {
        "api_key": api_key,
        "q": short_term,
        "limit": limit,
        "offset": random.randint(0, 15),   # vary results across calls
        "rating": "pg-13",
        "lang": "en"
    }

    response = requests.get(GIPHY_BASE_URL, params=params, timeout=10)
    response.raise_for_status()
    data = response.json()

    results = []
    for item in data.get("data", []):
        gif_url = (
            item.get("images", {})
            .get("original", {})
            .get("url", "")
        )
        if gif_url:
            results.append({
                "title": item.get("title", ""),
                "gif_url": gif_url,
                "gif_id": item.get("id", "")
            })

    return results


def pick_unique_gif(results: list[dict], used_ids: set) -> dict | None:
    """
    Pick a result whose gif_id hasn't been used yet.
    Falls back to a random result if all are used.
    """
    if not results:
        return None

    unused = [r for r in results if r["gif_id"] not in used_ids]
    if unused:
        return random.choice(unused[:5])

    return random.choice(results)