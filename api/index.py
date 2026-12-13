"""MenuMate API (FastAPI on Vercel). Stateless: the browser sends what each agent needs."""
import base64
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent / "_lib"))

# Local dev: read keys from .env (git-ignored). On Vercel, use project env vars.
_env = pathlib.Path(__file__).parent.parent / ".env"
if _env.exists():
    for line in _env.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from pydantic import BaseModel  # noqa: E402

import agents  # noqa: E402

app = FastAPI(title="MenuMate")
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")


def _key() -> str:
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise HTTPException(500, "GEMINI_API_KEY is not set on the server")
    return key


class MenuIn(BaseModel):
    menu_text: str = ""
    image_base64: str = ""
    mime_type: str = "image/jpeg"


class ChildIn(BaseModel):
    name: str
    age: int
    allergies: list[str] = []
    avoid: list[str] = []
    goal: str = ""


class PlanIn(BaseModel):
    dishes: list[dict]
    child: ChildIn


@app.post("/api/menu-agent")
def menu_agent(body: MenuIn):
    if not body.menu_text.strip() and not body.image_base64:
        raise HTTPException(400, "Send menu text or a menu photo")
    trace, state = [], {"dishes": []}
    image = (base64.b64decode(body.image_base64), body.mime_type) if body.image_base64 else None
    try:
        report = agents.run_menu_agent(_key(), MODEL, body.menu_text, image, state, trace.append)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"Agent error: {e}")
    return {"dishes": state["dishes"], "report": report, "trace": trace}


@app.post("/api/parent-agent")
def parent_agent(body: PlanIn):
    child = body.child
    state = {"dishes": body.dishes,
             "children": {child.name: {"age": child.age, "allergies": child.allergies,
                                       "avoid": child.avoid, "goal": child.goal}}}
    trace, proposals = [], []
    try:
        message = agents.run_parent_agent(_key(), MODEL, state, child.name, proposals, trace.append)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"Agent error: {e}")
    return {"message": message, "proposals": proposals, "trace": trace}


# Local dev only: Vercel serves index.html itself.
@app.get("/")
def home():
    return FileResponse(pathlib.Path(__file__).parent.parent / "index.html")
