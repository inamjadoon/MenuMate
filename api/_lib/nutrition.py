"""Nutrition lookup from USDA FoodData Central (real data, cached locally).

Values from USDA are per 100 g. The agent never invents numbers: it only
estimates ingredient names and grams, and this module does the maths.
"""
import json
import os
import pathlib

import threading

import requests

_LOCK = threading.Lock()

BUNDLED_CACHE = pathlib.Path(__file__).parent / "nutrition_cache.json"
# Vercel's disk is read-only except /tmp, so new lookups are cached there.
CACHE_FILE = BUNDLED_CACHE if os.access(BUNDLED_CACHE.parent, os.W_OK) and not os.getenv("VERCEL") \
    else pathlib.Path("/tmp/nutrition_cache.json")
FDC_URL = "https://api.nal.usda.gov/fdc/v1/foods/search"

# USDA nutrient name -> our key
NUTRIENTS = {
    "Protein": "protein_g",
    "Total lipid (fat)": "fat_g",
    "Carbohydrate, by difference": "carbs_g",
    "Fiber, total dietary": "fiber_g",
    "Sodium, Na": "sodium_mg",
    "Iron, Fe": "iron_mg",
    "Calcium, Ca": "calcium_mg",
}
KEYS = ["energy_kcal"] + list(NUTRIENTS.values())


def _load_cache() -> dict:
    cache = {}
    for f in {BUNDLED_CACHE, CACHE_FILE}:
        if f.exists():
            cache.update(json.loads(f.read_text(encoding="utf-8")))
    return cache


def _save_cache(cache: dict) -> None:
    CACHE_FILE.write_text(json.dumps(cache, indent=1, ensure_ascii=False), encoding="utf-8")


# Common names USDA spells differently.
ALIASES = {"breadcrumbs": "bread crumbs", "bread crumb": "bread crumbs", "panko": "bread crumbs",
           "scallion": "green onions", "scallions": "green onions", "spring onion": "green onions",
           "cilantro": "coriander leaves", "eggplant": "eggplant raw", "aubergine": "eggplant raw",
           "courgette": "zucchini", "chickpeas": "chickpeas cooked", "lentils": "lentils cooked"}

PROCESSED = {"powder", "dried", "dehydrated", "frozen", "canned", "juice", "white", "yolk", "babyfood",
             "mix", "flour", "sauce", "paste", "glutinous", "imitation", "substitute", "solids", "concentrate"}


def _match_score(query: str, description: str) -> float:
    """Prefer plain, whole foods whose name starts like the query (USDA search order is noisy)."""
    q = set(query.replace(",", " ").split())
    words = description.lower().replace(",", " ").split()
    score = sum(w in words or w + "s" in words for w in q) * 3.0
    if words and (words[0] in q or words[0].rstrip("s") in q):
        score += 3
    score -= sum(2 for w in words if w in PROCESSED and w not in q)
    if "raw" in words and "cooked" not in q:
        score += 1
    return score - 0.15 * len(words)


def per_100g(ingredient: str) -> dict:
    """Return nutrients per 100 g for an ingredient, or {'error': ...}."""
    key = ingredient.lower().strip()
    key = ALIASES.get(key, key)
    cache = _load_cache()
    if key in cache:
        return cache[key]
    try:
        r = requests.get(
            FDC_URL,
            params={
                "api_key": os.getenv("FDC_API_KEY", "DEMO_KEY"),
                "query": key,
                "pageSize": 15,
                "dataType": "Foundation,SR Legacy",
            },
            timeout=20,
        )
        r.raise_for_status()
        foods = r.json().get("foods", [])
    except Exception as e:  # network, rate limit
        return {"error": f"USDA lookup failed: {e}"}
    if not foods:
        return {"error": f"No USDA match for '{ingredient}'"}
    food = max(foods, key=lambda f: _match_score(key, f.get("description", "")))
    out ={k: 0.0 for k in KEYS}
    for n in food.get("foodNutrients", []):
        name, unit, value = n.get("nutrientName", ""), n.get("unitName", ""), n.get("value")
        if value is None:
            continue
        if name.startswith("Energy") and unit == "KCAL" and not out["energy_kcal"]:
            out["energy_kcal"] = float(value)
        elif name in NUTRIENTS:
            out[NUTRIENTS[name]] = float(value)
    out["usda_match"] = food.get("description", "")
    out["fdc_id"] = food.get("fdcId")
    with _LOCK:
        cache = _load_cache()
        cache[key] = out
        _save_cache(cache)
    return out


def for_grams(ingredient: str, grams: float) -> dict:
    base = per_100g(ingredient)
    if "error" in base:
        return base
    f = float(grams) / 100.0
    res = {k: round(base[k] * f, 1) for k in KEYS}
    res["usda_match"] = base["usda_match"]
    res["fdc_id"] = base["fdc_id"]
    return res
