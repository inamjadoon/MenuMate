"""MenuMate agents: Gemini plans and calls tools; code does all maths and safety checks.

Menu Agent  : reads the canteen menu, breaks dishes into ingredients, calls the
              nutrition + health tools, reviews each day, writes a canteen report.
Parent Agent: reads a child's profile, asks the tools for safe dishes, proposes
              a pre-order per day. The tool refuses unsafe dishes (allergy lock),
              and the parent confirms before anything is ordered.
"""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from google import genai
from google.genai import types

import nutrition
import rules

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]


def run_agent(client, model: str, system: str, parts: list, tools: list[Callable],
              on_step: Callable[[str], None], max_steps: int = 40) -> str:
    """Generic tool loop: model -> tool calls -> results -> model ... -> final text."""
    by_name = {t.__name__: t for t in tools}
    config = types.GenerateContentConfig(
        system_instruction=system,
        tools=tools,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        temperature=0.2,
        thinking_config=types.ThinkingConfig(thinking_level="low"),
    )
    contents = [types.Content(role="user", parts=parts)]
    for _ in range(max_steps):
        resp = None
        for attempt in range(3):
            try:
                resp = client.models.generate_content(model=model, contents=contents, config=config)
                break
            except Exception as e:
                msg = str(e)
                if "hinking" in msg and config.thinking_config is not None:
                    config.thinking_config = None  # model without thinking levels
                elif attempt < 2 and any(c in msg for c in ("429", "500", "502", "503", "504", "UNAVAILABLE")):
                    on_step(f"⏳ AI service busy, retrying… ({msg[:80]})")
                    time.sleep(2 * (attempt + 1))
                else:
                    raise
        calls = resp.function_calls or []
        if not calls:
            return resp.text or ""
        contents.append(resp.candidates[0].content)

        def call(c):
            try:
                return by_name[c.name](**dict(c.args or {}))
            except Exception as e:
                return {"error": str(e)}

        # Independent tool calls run in parallel (e.g. every dish of the menu at once).
        if len({c.name for c in calls}) == 1 and calls[0].name != "propose_order":
            with ThreadPoolExecutor(max_workers=8) as pool:
                outs = list(pool.map(call, calls))
        else:
            outs = [call(c) for c in calls]
        results = []
        for c, out in zip(calls, outs):
            on_step(f"🔧 **{c.name}**({json.dumps(dict(c.args or {}), ensure_ascii=False)[:160]})")
            on_step(f"   ↳ {json.dumps(out, ensure_ascii=False)[:220]}")
            results.append(types.Part.from_function_response(name=c.name, response={"result": out}))
        contents.append(types.Content(role="user", parts=results))
    return "Stopped: too many steps."


# ---------------------------------------------------------------- Menu Agent

MENU_SYSTEM = """You are MenuMate's Menu Agent for a school canteen.
Goal: turn this week's menu into checked, nutrition-calculated dishes.
Steps:
1. Read the menu (image or text). Each dish is one meal choice a child can pick.
2. Call analyze_dish for EVERY dish, all in one turn (parallel calls). Estimate a realistic child-size portion
   as ingredients with grams, using simple English food names that exist in the
   USDA database (e.g. 'white rice cooked:150; egg:60; tomato:120; vegetable oil:8').
   Never put commas inside ingredient names. Include cooking oil and salt/soy sauce.
   dish_name: the English name; if the menu also gives a non-English name,
   add it once in brackets, e.g. 'Chicken biryani (Biryani)'.
3. Then call review_day for every day, all in one turn.
4. Finish with a SHORT report for the canteen manager (max 150 words, no tables):
   one line on overall health, then bullet points per day with problems found,
   and concrete swaps using dishes already on this menu or simple cooking
   changes (steam instead of fry, less salt).
Never invent nutrition numbers: only use numbers returned by tools."""


def menu_tools(state: dict) -> list[Callable]:
    dishes = state["dishes"]
    lock = threading.Lock()

    def analyze_dish(day: str, dish_name: str, ingredients: str, price: float,
                     tags: str) -> dict:
        """Calculate nutrition for one dish from USDA data and detect allergens.

        Args:
            day: Monday..Friday.
            dish_name: dish name in English (original name in brackets).
            ingredients: 'name:grams; name:grams' for one child portion.
            price: price per portion if shown on the menu, else 0.
            tags: comma-separated, e.g. 'vegetables, fried, spicy, pork, vegetarian'.
        """
        tags = [t.strip().lower() for t in (tags or "").split(",") if t.strip()]
        items, totals, sources, missing = [], {k: 0.0 for k in nutrition.KEYS}, [], []
        for part in ingredients.split(";"):
            if ":" not in part:
                continue
            name, grams = part.rsplit(":", 1)
            try:
                items.append({"name": name.strip(), "grams": float(grams.strip().rstrip("g"))})
            except ValueError:
                continue
        with ThreadPoolExecutor(max_workers=8) as pool:
            looked_up = list(pool.map(lambda i: nutrition.for_grams(i["name"], i["grams"]), items))
        for item, n in zip(items, looked_up):
            name = item["name"]
            if "error" in n:
                missing.append(name)
                continue
            for k in nutrition.KEYS:
                totals[k] += n[k]
            sources.append(f"{name} → USDA {n['fdc_id']} ({n['usda_match']})")
        totals = {k: round(v, 1) for k, v in totals.items()}
        light, issues = rules.score_meal(totals)
        dish = {
            "day": day, "name": dish_name, "price": price, "ingredients": items,
            "nutrition": totals, "light": light, "issues": issues,
            "allergens": rules.detect_allergens([i["name"] for i in items] + [n.get("usda_match", "") for n in looked_up]),
            "tags": tags, "sources": sources, "missing_data": missing,
        }
        with lock:
            dishes[:] = [d for d in dishes if not (d["day"] == day and d["name"] == dish_name)]
            dishes.append(dish)
        return {k: dish[k] for k in ("name", "nutrition", "light", "issues", "allergens", "missing_data")}

    def review_day(day: str) -> dict:
        """Check one day's choices: is there a vegetable option, a protein option, too many fried dishes?"""
        today = [d for d in dishes if d["day"] == day]
        if not today:
            return {"error": f"No dishes analyzed for {day}"}
        notes = []
        if not any("vegetables" in d["tags"] or "vegetarian" in d["tags"] for d in today):
            notes.append("no vegetable-rich option")
        if not any(d["nutrition"]["protein_g"] >= rules.LUNCH["protein_g_min"] for d in today):
            notes.append("no option with enough protein")
        fried = [d["name"] for d in today if "fried" in d["tags"]]
        if len(fried) > len(today) / 2:
            notes.append(f"most options are fried: {fried}")
        greens = sum(d["light"] == "green" for d in today)
        return {"day": day, "options": len(today), "green_options": greens, "notes": notes or ["balanced"]}

    return [analyze_dish, review_day]


def run_menu_agent(api_key: str, model: str, menu_text: str, image: tuple | None,
                   state: dict, on_step) -> str:
    client = genai.Client(api_key=api_key)
    parts = [types.Part.from_text(text="This week's canteen menu:\n" + (menu_text or "(see image)"))]
    if image:
        parts.append(types.Part.from_bytes(data=image[0], mime_type=image[1]))
    return run_agent(client, model, MENU_SYSTEM, parts, menu_tools(state), on_step)


# -------------------------------------------------------------- Parent Agent

PARENT_SYSTEM = """You are MenuMate's Parent Agent. You help one parent plan their
child's school lunches for next week.
Steps:
1. Call get_child_profile.
2. Call list_safe_dishes for every day on the menu, all in one turn. Then pick the best safe dish for
   the child's goals (prefer green lights, enough protein, vegetables), then call
   propose_order with a one-line reason. If propose_order refuses, pick another.
3. Finish with a short, warm weekly message (max 150 words, no tables) to the parent in simple words:
   picks per day with why, dishes to avoid and why, and 1-2 dinner tips to fill
   gaps (e.g. little fruit or vegetables). Remind them they must confirm the order.
Refer to the child by name only (no he/she pronouns). Only use numbers returned by tools."""


def parent_tools(state: dict, child_name: str, proposals: list) -> list[Callable]:
    child = state["children"][child_name]

    def _unsafe_reason(dish: dict) -> str | None:
        bad = set(dish["allergens"]) & set(child["allergies"])
        if bad:
            return f"contains {', '.join(sorted(bad))} (allergy)"
        text = " ".join([dish["name"], *(i["name"] for i in dish["ingredients"]),
                         *dish["tags"], *dish.get("sources", [])]).lower()
        for food in child["avoid"]:
            words = rules.AVOID_SYNONYMS.get(food.lower().strip(), [food.lower().strip()])
            hit = next((w for w in words if w and w in text), None)
            if hit:
                return f"contains {hit} ({food}: family avoids it)"
        return None

    def get_child_profile() -> dict:
        """Get the child's age, allergies, foods to avoid and health goals."""
        return {"name": child_name, **child}

    def list_safe_dishes(day: str) -> dict:
        """List the dishes on a day that are safe for this child, and the excluded ones with reasons."""
        safe, excluded = [], []
        for d in state["dishes"]:
            if d["day"] != day:
                continue
            reason = _unsafe_reason(d)
            if reason:
                excluded.append({"dish": d["name"], "reason": reason})
            else:
                safe.append({"dish": d["name"], "light": d["light"], "issues": d["issues"],
                             "nutrition": d["nutrition"], "tags": d["tags"], "price": d["price"]})
        return {"day": day, "safe": safe, "excluded": excluded}

    def propose_order(day: str, dish_name: str, reason: str) -> dict:
        """Propose pre-ordering a dish for the child. Refused if unsafe. The parent must confirm."""
        dish = next((d for d in state["dishes"] if d["day"] == day and d["name"] == dish_name), None)
        if not dish:
            return {"ok": False, "error": "dish not on menu for that day"}
        bad = _unsafe_reason(dish)
        if bad:
            return {"ok": False, "refused": f"Allergy lock: {bad}"}
        proposals[:] = [p for p in proposals if p["day"] != day]
        proposals.append({"day": day, "dish": dish_name, "reason": reason, "price": dish["price"]})
        return {"ok": True, "status": "proposed, waiting for parent confirmation"}

    return [get_child_profile, list_safe_dishes, propose_order]


def run_parent_agent(api_key: str, model: str, state: dict, child_name: str,
                     proposals: list, on_step) -> str:
    client = genai.Client(api_key=api_key)
    parts = [types.Part.from_text(text=f"Plan next week's school lunches for {child_name}.")]
    return run_agent(client, model, PARENT_SYSTEM, parts,
                     parent_tools(state, child_name, proposals), on_step)
