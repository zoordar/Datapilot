from dataclasses import replace
import os
import json
import tempfile
import uuid
import threading
import webbrowser
import sys
import re
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from data import ROOT, Ledger, sample
from analysis import answer, Clarify, intention
from research import LocalModel

temp = tempfile.TemporaryDirectory()
lock = threading.Lock()


class Workspace:
    def __init__(self):
        self.model = (
            LocalModel(os.environ["DATAPILOT_GGUF"])
            if os.getenv("DATAPILOT_GGUF")
            else None
        )
        self.reset()

    def reset(self, text=None):
        ledger = Ledger(
            text if text is not None else sample(),
            Path(temp.name) / (uuid.uuid4().hex + ".db"),
        )
        if hasattr(self, "ledger"):
            Path(self.ledger.path).unlink(missing_ok=True)
        self.ledger = ledger
        self.demo = text is None
        self.trained = None

    def fit(self):
        from models import train

        if not self.trained:
            self.trained = train(self.ledger)
        return self.trained


state = Workspace()
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@app.middleware("http")
async def local(request: Request, call_next):
    if request.method == "POST":
        if (
            request.headers.get("origin") != "http://" + request.headers.get("host", "")
            or request.headers.get("content-type") != "application/json"
        ):
            return Response(status_code=403)
        if int(request.headers.get("content-length", "0")) > 5000000:
            return JSONResponse({"error": "Maximum upload 4 MB."}, 413)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; font-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/demo.csv")
def demo():
    return Response(
        sample(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=retail.csv"},
    )


def scenario_request(q):
    def change(field):
        m = re.search(
            r"(increase|raise|boost|reduce|cut|lower|decrease)\s+(?:my |the )?"
            + field
            + r"\s+(?:by )?(\d+(?:\.\d+)?)\s*%",
            q.lower(),
        )
        if not m:
            raise Clarify(
                "Specify both changes, for example “increase marketing by 20% and reduce prices by 5% for net profit”."
            )
        return float(m[2]) * (
            -1 if m[1] in ["reduce", "cut", "lower", "decrease"] else 1
        )

    if not re.search(r"\b(gross|net) profits?\b", q.lower()):
        raise Clarify(
            "Which profit measure should the scenario use?",
            ["gross profit", "net profit"],
        )
    hits = [
        r for r in state.ledger.index if re.search(r"\b" + r.lower() + r"\b", q.lower())
    ]
    if len(hits) > 1:
        raise Clarify("Select one region per scenario.")
    marketing = change(r"marketing(?: budget| spend)?")
    price = change(r"(?:product )?prices?")
    if (
        not (-80 <= marketing <= 200 and -60 <= price <= 100)
        or not marketing.is_integer()
        or not price.is_integer()
    ):
        raise Clarify(
            "Use whole percentages. Marketing supports −80 to +200 and price −60 to +100."
        )
    if len(re.findall("%", q)) != 2 or re.search(r"\b20\d\d\b", q):
        raise Clarify(
            "Use two percentage changes without a date. The model uses a fixed reference day."
        )
    return dict(
        marketing=marketing,
        price=price,
        region=hits[0] if hits else None,
        metric="net profit" if "net profit" in q.lower() else "gross profit",
    )


@app.post("/api")
def api(payload: dict):
    with lock:
        try:
            op = payload["action"]
            if op == "import":
                state.reset(payload["text"])
            if op == "reset":
                state.reset()
            ledger = state.ledger
            if op in ["info", "import", "reset"]:
                return dict(
                    **ledger.info,
                    demo=state.demo,
                    llm=bool(state.model),
                    preview=ledger.rows[:6],
                )
            if op == "ask":
                q = payload["question"].strip()
                if "%" in q or q.lower().startswith(("if ", "what if")):
                    return {"scenario": scenario_request(q)}
                p = intention(q, ledger)
                proposed = state.model.infer(q, True) if state.model else p.metric
                try:
                    result = answer(ledger, q, replace(p, metric=proposed))
                except Clarify:
                    if p.metric == proposed:
                        raise
                    result = answer(ledger, q, p)
                return dict(**result, proposed=proposed)
            if op == "source":
                plan = intention(payload["question"], ledger)
                answer(ledger, payload["question"])
                from analysis import previous

                return {
                    "rows": [
                        [d, r, u, p / 100, c / 100, a / 100, h / 100]
                        for d, r, u, p, c, a, h in ledger.rows
                        if (not plan.region or plan.region == r)
                        and (
                            plan.start <= str(d) <= plan.end
                            or plan.compare
                            and previous(plan.start) <= str(d) <= previous(plan.end)
                        )
                    ]
                }
            if op == "train":
                return state.fit()[0]
            if op == "scenario":
                return state.fit()[1](
                    payload["region"],
                    float(payload["marketing"]),
                    float(payload["price"]),
                    payload["metric"],
                )
            if op == "research":
                result = ROOT / "results.json"
                return {
                    "summary": json.loads(result.read_text())
                    if result.exists()
                    else [],
                    "cases": json.loads((ROOT / "questions.json").read_text()),
                }
            raise ValueError("Unknown action")
        except Clarify as e:
            return {"clarify": str(e), "options": e.choices}
        except (ValueError, KeyError, TypeError, OverflowError) as e:
            return {"error": str(e)}


app.mount("/", StaticFiles(directory=ROOT / "public", html=True))
if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8765"))
    if "--open" in sys.argv:
        threading.Timer(1.5, webbrowser.open, args=[f"http://127.0.0.1:{port}"]).start()
    uvicorn.run(
        app, host="127.0.0.1" if "--container" not in sys.argv else "0.0.0.0", port=port
    )
