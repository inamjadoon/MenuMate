"""Deterministic rules: allergens and health thresholds.

DEMO THRESHOLDS: simple per-meal limits for a school lunch (ages ~6-12).
They are editable here and should be replaced with official guideline values
(your country's official school meal guideline) before real use.
"""

ALLERGENS = {
    "peanut": ["peanut", "groundnut"],
    "tree nut": ["almond", "cashew", "walnut", "pistachio", "hazelnut", "pecan"],
    "milk": ["milk", "cheese", "butter", "yogurt", "yoghurt", "cream", "paneer", "ghee", "whey", "mozzarella"],
    "egg": ["egg", "mayonnaise"],
    "fish": ["fish", "salmon", "tuna", "cod", "carp", "tilapia"],
    "shellfish": ["shrimp", "prawn", "crab", "lobster", "shellfish"],
    "wheat/gluten": ["wheat", "flour", "noodle", "bread", "bun", "dumpling", "roti", "paratha", "pasta", "dough",
                     "pizza", "crust", "toast", "tortilla", "wrap", "cracker", "biscuit", "cake", "batter", "couscous",
                     "semolina", "spaghetti", "macaroni", "naan", "pita", "bagel", "croissant", "barley", "rye"],
    "soy": ["soy", "tofu", "edamame"],
    "sesame": ["sesame"],
}

# Foods a family may avoid -> words that reveal them in dish/ingredient names.
AVOID_SYNONYMS = {
    "pork": ["pork", "ham", "bacon", "lard", "sausage", "char siu", "pepperoni", "salami", "prosciutto"],
    "beef": ["beef", "steak", "veal", "brisket", "oxtail"],
    "chicken": ["chicken", "poultry"],
    "seafood": ["fish", "shrimp", "prawn", "crab", "squid", "clam", "oyster", "mussel", "lobster"],
    "alcohol": ["wine", "beer", "rum", "liquor", "mirin", "cooking wine"],
    "meat": ["pork", "ham", "bacon", "beef", "chicken", "lamb", "mutton", "duck", "sausage"],
    "spicy": ["spicy", "chili", "chilli", "sichuan pepper", "hot pepper"],
}

LUNCH = {
    "energy_kcal_min": 450,
    "energy_kcal_max": 800,
    "protein_g_min": 15,
    "fat_g_max": 30,
    "sodium_mg_max": 800,
}


def detect_allergens(ingredient_names: list[str]) -> list[str]:
    found = set()
    text = " ".join(ingredient_names).lower()
    # Names that contain an allergen word but are not that allergen.
    for phrase, plain in {"peanut butter": "peanut", "butter peanut": "peanut", "almond butter": "almond",
                          "cocoa butter": "cocoa", "butternut": "squash", "coconut milk": "coconut",
                          "almond milk": "almond", "soy milk": "soy", "oat milk": "oat"}.items():
        text = text.replace(phrase, plain)
    for allergen, words in ALLERGENS.items():
        if any(w in text for w in words):
            found.add(allergen)
    return sorted(found)


def score_meal(n: dict) -> tuple[str, list[str]]:
    """Return (light, issues) for one meal's nutrient totals."""
    issues = []
    if n["energy_kcal"] < LUNCH["energy_kcal_min"]:
        issues.append(f"low energy ({n['energy_kcal']:.0f} kcal)")
    if n["energy_kcal"] > LUNCH["energy_kcal_max"]:
        issues.append(f"high energy ({n['energy_kcal']:.0f} kcal)")
    if n["protein_g"] < LUNCH["protein_g_min"]:
        issues.append(f"low protein ({n['protein_g']:.0f} g)")
    if n["fat_g"] > LUNCH["fat_g_max"]:
        issues.append(f"high fat ({n['fat_g']:.0f} g)")
    if n["sodium_mg"] > LUNCH["sodium_mg_max"]:
        issues.append(f"high salt ({n['sodium_mg']:.0f} mg sodium)")
    light = "green" if not issues else ("yellow" if len(issues) == 1 else "red")
    return light, issues
