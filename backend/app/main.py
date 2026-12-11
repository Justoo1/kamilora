from pathlib import Path

from fastapi.responses import HTMLResponse, JSONResponse

from core.app import create_app

app = create_app()

_TEMPLATES_DIR = Path(__file__).parent / "templates"


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def home():
    return (_TEMPLATES_DIR / "home.html").read_text(encoding="utf-8")


@app.get("/docs", response_class=HTMLResponse, include_in_schema=False)
async def custom_swagger():
    return (_TEMPLATES_DIR / "docs.html").read_text(encoding="utf-8")


@app.get("/redoc", response_class=HTMLResponse, include_in_schema=False)
async def custom_redoc():
    return (_TEMPLATES_DIR / "redoc.html").read_text(encoding="utf-8")


@app.get("/health", tags=["health"])
def health_check():
    return JSONResponse({"status": "ok"})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)


# ------------------- Run the Application ------------------- #
# Run with: uvicorn main:app --reload
# fastapi dev main.py
