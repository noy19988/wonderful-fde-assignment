"""Starts the backend server (FastAPI) and connects the routes.

Run from the backend folder:  .venv/bin/python main.py
"""

import logging
import os

import uvicorn
from fastapi import FastAPI

import routes

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)

app = FastAPI(title="Airport Investment Agent")
app.include_router(routes.router)

if __name__ == "__main__":
    uvicorn.run(app, host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 8010)))
