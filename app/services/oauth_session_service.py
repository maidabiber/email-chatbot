import json
from secrets import token_urlsafe

from redis import Redis


SESSION_TTL = 600

client = Redis(
    host="127.0.0.1",
    port=6380,
    decode_responses=True,
    socket_connect_timeout=2,
    socket_timeout=2,
)


def create_oauth_session(state: str, code_verifier: str) -> str:
    session_id = token_urlsafe(32)
    data = json.dumps({"state": state, "code_verifier": code_verifier})
    client.set(f"oauth:session:{session_id}", data, ex=SESSION_TTL)
    return session_id


def consume_oauth_session(session_id: str) -> dict[str, str] | None:
    data = client.getdel(f"oauth:session:{session_id}")
    return json.loads(data) if data is not None else None
