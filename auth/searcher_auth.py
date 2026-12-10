from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from fastapi import HTTPException
from auth.owner_auth import get_session_secret

_SALT = "searcher-token"
_MAX_AGE_SECONDS = 21600


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_session_secret(), salt=_SALT)


def issue_token(searcher_id: int, event_id: int) -> str:
    return _serializer().dumps({"searcher_id": searcher_id, "event_id": event_id})


def verify_token(token: str, event_id: int) -> int:
    try:
        data = _serializer().loads(token, max_age=_MAX_AGE_SECONDS)
    except (BadSignature, SignatureExpired):
        raise HTTPException(status_code=401, detail="invalid or expired token")
    if data.get("event_id") != event_id:
        raise HTTPException(status_code=401, detail="invalid or expired token")
    return data["searcher_id"]
