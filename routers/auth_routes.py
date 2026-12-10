"""Owner authentication: register/login/logout/me, session-cookie based."""
from fastapi import APIRouter, Depends, HTTPException, Request

from auth import owner_auth
from db import database

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _public_owner(owner: dict) -> dict:
    return {k: v for k, v in owner.items() if k not in ("password_hash", "password_salt")}


@router.post("/register")
async def register(request: Request):
    body = await request.json()
    email = body["email"]
    password = body["password"]
    display_name = body["display_name"]

    if database.get_owner_by_email(email) is not None:
        raise HTTPException(409, "email already registered")

    password_hash, password_salt = owner_auth.hash_password(password)
    owner_id = database.create_owner(email, password_hash, password_salt, display_name)
    request.session["owner_id"] = owner_id

    return {"id": owner_id, "email": email, "display_name": display_name}


@router.post("/login")
async def login(request: Request):
    body = await request.json()
    email = body["email"]
    password = body["password"]

    owner = database.get_owner_by_email(email)
    if owner is None or not owner_auth.verify_password(
        password, owner["password_hash"], owner["password_salt"]
    ):
        raise HTTPException(401, "invalid credentials")

    request.session["owner_id"] = owner["id"]
    return _public_owner(owner)


@router.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return {}


@router.get("/me")
async def me(owner: dict = Depends(owner_auth.require_owner)):
    return _public_owner(owner)
