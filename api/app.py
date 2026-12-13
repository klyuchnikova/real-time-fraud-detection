import hashlib
import hmac
import json
import logging
import os
import secrets
from pathlib import Path
from uuid import uuid4

from storage.db import database
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, SecretStr

app = FastAPI(title="Погасший маяк", docs_url=None)
cookie = "beacon_session"
logger = logging.getLogger("uvicorn.error")


class Credentials(BaseModel):
    model_config = {"extra": "forbid"}
    username: str = Field(pattern=r"^[a-z0-9_]{3,32}$")
    password: SecretStr = Field(min_length=10, max_length=128)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({"code": "invalid_input", "message": "invalid_input"}, status_code=422)


@app.exception_handler(HTTPException)
async def error(request, exc):
    return JSONResponse({"code": exc.detail, "message": exc.detail}, status_code=exc.status_code)


@app.middleware("http")
async def check_origin(request: Request, call_next):
    if request.method == "POST" and request.headers.get("origin") not in (None, os.getenv("SITE_ORIGIN", "http://localhost:8080")):
        return JSONResponse({"code": "origin", "message": "origin"}, status_code=403)
    response = await call_next(request)
    route = request.scope.get("route")
    if route and getattr(request.state, "user_id", None):
        logger.info(json.dumps({"event": "request", "user_id": request.state.user_id,
                                "route": route.path, "status": response.status_code}))
    response.headers["Cache-Control"] = "no-store"
    return response


def derive(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=1, maxmem=67108864).hex()


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def current(cursor, request):
    cursor.execute("""SELECT a.id, a.username FROM sessions s JOIN accounts a ON a.id=s.user_id
                      WHERE s.token_hash=%s AND s.expires_at>now()""",
                   (digest(request.cookies.get(cookie, "")),))
    user = cursor.fetchone()
    if not user:
        raise HTTPException(401, "unauthenticated")
    request.state.user_id = str(user[0])
    return {"user_id": str(user[0]), "username": user[1]}


def start_session(cursor, request, response, user_id, username, event):
    token = secrets.token_urlsafe(32)
    cursor.execute("DELETE FROM sessions WHERE token_hash=%s OR expires_at<=now()",
                   (digest(request.cookies.get(cookie, "")),))
    cursor.execute("INSERT INTO sessions VALUES (%s,%s,now()+interval '7 days')", (digest(token), user_id))
    response.set_cookie(cookie, token, max_age=604800, httponly=True, samesite="strict",
                        secure=os.getenv("SITE_ORIGIN", "").startswith("https://"))
    request.state.user_id = str(user_id)
    logger.info(json.dumps({"event": event, "user_id": str(user_id)}))
    return {"user_id": str(user_id), "username": username}


@app.post("/auth/register", status_code=201)
def register(body: Credentials, request: Request, response: Response):
    salt = secrets.token_bytes(16)
    password_hash = salt.hex() + "." + derive(body.password.get_secret_value(), salt)
    with database() as cursor:
        cursor.execute("""INSERT INTO accounts (id,username,password_hash) VALUES (%s,%s,%s)
                          ON CONFLICT (username) DO NOTHING RETURNING id""", (uuid4(), body.username, password_hash))
        user = cursor.fetchone()
        if not user:
            raise HTTPException(409, "username_taken")
        return start_session(cursor, request, response, user[0], body.username, "registered")


@app.post("/auth/login")
def login(body: Credentials, request: Request, response: Response):
    with database() as cursor:
        cursor.execute("SELECT id,password_hash FROM accounts WHERE username=%s", (body.username,))
        user = cursor.fetchone()
        salt, expected = user[1].split(".") if user else ("00"*16, "")
        if not hmac.compare_digest(derive(body.password.get_secret_value(), bytes.fromhex(salt)), expected):
            raise HTTPException(401, "invalid_credentials")
        return start_session(cursor, request, response, user[0], body.username, "login")


@app.get("/auth/me")
def me(request: Request):
    with database() as cursor:
        return current(cursor, request)


@app.post("/auth/logout", status_code=204)
def logout(request: Request):
    with database() as cursor:
        user = current(cursor, request)
        cursor.execute("DELETE FROM sessions WHERE token_hash=%s", (digest(request.cookies[cookie]),))
    logger.info(json.dumps({"event": "logout", "user_id": user["user_id"]}))
    response = Response(status_code=204)
    response.delete_cookie(cookie)
    return response


@app.post("/speech/transcribe")
async def dictate(request: Request):
    from starlette.concurrency import run_in_threadpool
    from speech.recognizer import MAX_SAMPLES, transcribe

    def authenticate():
        with database() as cursor:
            current(cursor, request)

    await run_in_threadpool(authenticate)
    if request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(415, "expected_pcm16")
    pcm = bytearray()
    async for block in request.stream():
        if len(pcm) + len(block) > 2 * MAX_SAMPLES:
            raise HTTPException(413, "audio_too_long")
        pcm.extend(block)
    if len(pcm) < 3200 or len(pcm) % 2:
        raise HTTPException(422, "invalid_audio")
    try:
        text = await run_in_threadpool(transcribe, pcm)
    except FileNotFoundError:
        raise HTTPException(503, "speech_model_unavailable")
    return {"text": text}


@app.get("/")
def index():
    return FileResponse(Path(__file__).resolve().parents[1] / "web/index.html")


@app.get("/docs", include_in_schema=False)
def docs():
    assets = "/assets/vendor/swagger-ui-5.29.5"
    return get_swagger_ui_html(
        openapi_url=app.openapi_url,
        title="Погасший маяк · API",
        swagger_js_url=f"{assets}/swagger-ui-bundle.js",
        swagger_css_url=f"{assets}/swagger-ui.css",
        swagger_favicon_url=f"{assets}/favicon-32x32.png",
        swagger_ui_parameters={"validatorUrl": None},
    )

from api.play import routes
app.include_router(routes(database, current))

@app.get('/metrics',include_in_schema=False)
def metrics():
    from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
    return Response(generate_latest(),media_type=CONTENT_TYPE_LATEST)

from fastapi.staticfiles import StaticFiles
app.mount('/assets',StaticFiles(directory=Path(__file__).resolve().parents[1]/'web'),name='assets')

from api.spec import openapi
app.openapi = openapi
