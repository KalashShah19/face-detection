"""Owner authentication: register/login/logout/me, session-cookie based."""
import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request

from auth import owner_auth
from db import database

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _public_owner(owner: dict) -> dict:
    return {k: v for k, v in owner.items() if k not in ("password_hash", "password_salt")}


def _register_sync(email: str, password: str, display_name: str) -> dict:
    if database.get_owner_by_email(email) is not None:
        raise HTTPException(409, "email already registered")

    password_hash, password_salt = owner_auth.hash_password(password)
    owner_id = database.create_owner(email, password_hash, password_salt, display_name)
    return {"id": owner_id, "email": email, "display_name": display_name}


def _login_sync(email: str, password: str) -> dict:
    owner = database.get_owner_by_email(email)
    if owner is None or not owner_auth.verify_password(
        password, owner["password_hash"], owner["password_salt"]
    ):
        raise HTTPException(401, "invalid credentials")
    return _public_owner(owner)


@router.post("/register")
async def register(request: Request):
    body = await request.json()
    owner = await asyncio.to_thread(
        _register_sync, body["email"], body["password"], body["display_name"]
    )
    request.session["owner_id"] = owner["id"]
    return owner


@router.post("/login")
async def login(request: Request):
    body = await request.json()
    owner = await asyncio.to_thread(_login_sync, body["email"], body["password"])
    request.session["owner_id"] = owner["id"]
    return owner


@router.get("/logout")
def logout(request: Request):
    request.session.clear()
    return {}


@router.get("/me")
def me(owner: dict = Depends(owner_auth.require_owner)):
    return _public_owner(owner)
