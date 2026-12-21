from pathlib import Path

from google_auth_oauthlib.flow import Flow


CREDENTIALS_PATH = Path(__file__).resolve().parents[2] / "credentials.json"

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly"
]

REDIRECT_URI = "http://127.0.0.1:8000/auth/google/callback"


def generate_authorization_url() -> tuple[str, str, str]:
    flow = Flow.from_client_secrets_file(
        str(CREDENTIALS_PATH),
        scopes=SCOPES,
        redirect_uri=REDIRECT_URI,
        autogenerate_code_verifier=True
    )

    authorization_url, state = flow.authorization_url(
        access_type="offline"
    )

    return authorization_url, state, flow.code_verifier


def exchange_authorization_code(code: str, code_verifier: str) -> None:
    flow = Flow.from_client_secrets_file(
        str(CREDENTIALS_PATH),
        scopes=SCOPES,
        redirect_uri=REDIRECT_URI,
        code_verifier=code_verifier,
        autogenerate_code_verifier=False,
    )
    flow.fetch_token(code=code, timeout=10)
