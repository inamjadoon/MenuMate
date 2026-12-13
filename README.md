# MenuMate

Two AI agents that check a school canteen's weekly menu and tell each parent which meals are safe and healthy for their own child.

Built in 48 hours for the Agent Stack 48 hackathon (lablab, December 2026).

## Why we built it

Parents pay for school lunch. The canteen decides what goes on the plate.

In one of our countries, most schools run their own canteen and publish a new menu every week. Parents pay per dish or for a monthly plan. In the other, kids mostly buy food from the school canteen with pocket money. In both places the parent has the same problem: they see a list of dish names and have to guess what's in them. Is there peanut in that noodle dish? Is the soup loaded with salt? If their child is allergic, or the family doesn't eat pork, they have to check every dish, every week, by hand.

The canteen doesn't have an easy way to check its own menu either. Nobody calculates the nutrition. Menus get planned by habit.

MenuMate does that checking for both sides.

## What it does

1. The canteen pastes next week's menu, or uploads a photo of it.
2. The Menu Agent reads every dish, works out the likely ingredients and portion sizes, and looks up real nutrition values for each ingredient in the USDA FoodData Central database. It flags allergens, gives each dish a green, yellow or red light, checks every day for a vegetable option and a decent protein option, and writes a short report with concrete fixes ("bake the fish fingers instead of frying them").
3. The canteen manager reads the report and approves the menu. Nothing reaches parents before that.
4. A parent enters their child's profile once: age, allergies, foods the family avoids, a health goal.
5. The Parent Agent goes through the week, removes every dish that's unsafe for that child, picks the best remaining dish for each day and proposes a pre-order. Then it writes the parent a plain-language message: what it picked and why, what it skipped, and what to add at dinner.
6. The parent confirms the order. The canteen dashboard shows how many portions of each dish to cook and which children with allergies are eating on which day.

In our sample menu, Wednesday has peanut noodles, a ham sandwich and pork sausages. For a child with a peanut allergy whose family avoids pork, the agent finds no safe option that day and tells the parent to pack lunch. That one day shows what the product is for.

## Where the agents are

This isn't a chatbot wrapped around a menu. Each agent runs a loop with Gemini: the model decides which tool to call, our code runs it, the result goes back to the model, and it continues until the job is done. Every tool call is shown on screen so you can see what it did.

The Menu Agent has two tools:

| Tool | What the code does |
|---|---|
| `analyze_dish` | Takes the model's ingredient list with grams, looks each ingredient up in USDA FoodData Central, adds up calories, protein, fat, carbs, fibre, sodium, iron and calcium, detects allergens and scores the dish |
| `review_day` | Checks one day's choices: is there a vegetable-rich option, an option with enough protein, are most options fried |

The Parent Agent has three:

| Tool | What the code does |
|---|---|
| `get_child_profile` | Returns age, allergies, foods to avoid and goal |
| `list_safe_dishes` | Splits a day's dishes into safe and excluded, with the reason for each exclusion |
| `propose_order` | Adds a dish to the pre-order. Refuses it if the dish is unsafe for the child |

A few design rules hold the system together.

The model never produces a nutrition number. It only guesses ingredients and grams, which is the part a language model is reasonably good at. The maths runs in Python on USDA data, and every ingredient keeps its USDA FDC id so you can trace where a number came from.

Safety lives in code, not in the prompt. The allergy lock is inside `propose_order`. If the model tries to order a peanut dish for a peanut-allergic child, the tool says no and the model has to pick something else. The avoid check knows that ham, bacon, sausage and char siu are pork, and it also reads the USDA food descriptions, not just the names the model chose.

People make the decisions. The canteen approves the menu, the parent confirms the order.

## How it performed in testing

On a 15-dish, 5-day menu, the Menu Agent made 20 tool calls and finished in about 25 to 45 seconds. The Parent Agent planned a week in about 4 seconds. Uploading a photo of a 6-dish menu worked too; it read every dish off the image.

Testing caught a few things we then fixed. The USDA search returned "tomato powder" for "tomato" and "egg white" for "egg" until we wrote our own ranking of the results. "Peanut butter" was flagged as milk because of the word butter. A ham sandwich got past the pork filter once, before we added the synonym list.

We started with a larger Gemini model, and each step took 25 to 45 seconds on its own because of the model's thinking time. Switching to `gemini-3.5-flash-lite` with low thinking brought a step down to about a second and kept the full menu under Vercel's 60-second limit.

## Health rules

Per meal, a dish gets a problem flag for:

- less than 450 or more than 800 kcal
- less than 15 g protein
- more than 30 g fat
- more than 800 mg sodium

No flags is green, one is yellow, two or more is red. These are demo thresholds for children around 6 to 12. They live in `api/_lib/rules.py` so a school can swap in its country's official school meal guideline. We'd rather say that plainly than pretend they're official.

Allergens checked: peanut, tree nuts, milk, egg, fish, shellfish, wheat/gluten, soy, sesame.

## Run it locally

You need Python 3.10 or newer and two free API keys:

- Gemini: https://aistudio.google.com
- USDA FoodData Central: https://fdc.nal.usda.gov/api-key-signup (the shared demo key runs out after a handful of lookups)

Create a file called `.env` in the project folder:

```
GEMINI_API_KEY=your-gemini-key
FDC_API_KEY=your-usda-key
GEMINI_MODEL=gemini-3.5-flash-lite
```

Then, on Windows (PowerShell):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt uvicorn
.\.venv\Scripts\python.exe -m uvicorn api.index:app --port 8008
```

On macOS or Linux:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt uvicorn
.venv/bin/uvicorn api.index:app --port 8008
```

Open http://localhost:8008. The same command serves the page and the API, so there's nothing else to start. If port 8008 is busy, use `--port 8009`.


## Project layout

```
index.html                      the whole frontend (plain HTML and JavaScript)
api/index.py                    FastAPI app: /api/menu-agent and /api/parent-agent
api/_lib/agents.py              the agent loop, both agents and their tools
api/_lib/nutrition.py           USDA lookups, result ranking, cache
api/_lib/nutrition_cache.json   about 60 ingredients already looked up
api/_lib/rules.py               allergens, avoid-food synonyms, health thresholds
vercel.json                     routing and function timeout
```

The backend keeps no state between requests. The browser holds the menu, child profiles and orders in localStorage, which is enough for a demo where canteen and parent share one screen.

## Limits

- Ingredients and portions are the model's estimate from a dish name. A canteen should correct them for its real recipes, because a wrong guess there means wrong numbers after it.
- The health thresholds are demo values, as said above.
- Allergen detection is word matching on ingredients and USDA descriptions. It catches the common cases, not hidden ones like a sauce made with peanut oil that nobody wrote down. A real deployment needs the canteen to confirm allergens per dish.
- No accounts, no database, no payments. Data stays in one browser.

## What's next

Let the canteen edit and save recipes so each dish is analysed once and reused. Load official national guidelines and local food composition tables. Send the weekly message through WhatsApp or WeChat, where parents already are. Feed parent ratings back into the next week's Menu Agent run. Add real payment for pre-orders.

## Built with

Python, FastAPI, Google Gemini (function calling through `google-genai`), USDA FoodData Central, plain HTML and JavaScript, Vercel.
