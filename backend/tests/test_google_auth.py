import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError
from requests import Response

from cryptography.fernet import Fernet
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.models import EmailAccount, User
from app.main import app
from app.services import google_oauth_service, oauth_session_service


class GoogleOAuthTests(TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        path = Path(temp) / "client.json"
        path.write_text(json.dumps({"web": {
            "client_id": "test-client",
            "client_secret": "test-secret",
            "auth_uri": "https://example.com/auth",
            "token_uri": "https://example.com/token",
        }}))
        self.enterContext(patch.object(google_oauth_service, "CREDENTIALS_PATH", path))
        self.client = self.enterContext(TestClient(app, follow_redirects=False))
        self.storage = self.enterContext(patch.object(oauth_session_service, "client"))
        engine = create_engine("sqlite://", poolclass=StaticPool,
                               connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = self.enterContext(Session(engine))
        app.dependency_overrides[get_db] = lambda: self.db
        self.addCleanup(app.dependency_overrides.pop, get_db)
        self.key = Fernet.generate_key()
        self.enterContext(patch.dict("os.environ", GMAIL_TOKEN_KEY=self.key.decode()))
        self.identity = self.enterContext(patch.object(
            google_oauth_service.id_token, "verify_oauth2_token"
        ))
        sessions = {}
        self.storage.get.side_effect = sessions.get
        self.storage.delete.side_effect = lambda key: sessions.pop(key, None)
        self.storage.set.side_effect = lambda key, value, ex: sessions.update({key: value})
        self.storage.getdel.side_effect = lambda key: sessions.pop(key, None)
        self.send = self.enterContext(patch("requests.adapters.HTTPAdapter.send"))
        self.callback = "/auth/google/callback"

    def login(self):
        response = self.client.get("/auth/google/login")
        self.assertEqual(response.status_code, 302)
        params = parse_qs(urlsplit(response.headers["location"]).query)
        self.assertEqual(params["code_challenge_method"], ["S256"])
        self.assertEqual(set(params["scope"][0].split()), set(google_oauth_service.LOGIN_SCOPES))
        self.identity.return_value = {
            "sub": "user-1", "nonce": params["nonce"][0],
            "email": "alice@example.com", "email_verified": True,
        }
        self.assertEqual(params["redirect_uri"], ["http://127.0.0.1:8000" + self.callback])
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertEqual(self.storage.set.call_args.kwargs["ex"], 600)
        return params["state"][0]

    def mock_tokens(self, scope=None):
        response = Response()
        response.status_code = 200
        response._content = json.dumps({
            **({"scope": scope} if scope else {}),
            "access_token": "fake-token", "id_token": "fake-id",
            "refresh_token": "fake-refresh", "token_type": "Bearer",
        }).encode()

        def send(request, **kwargs):
            response.request = request
            response.url = request.url
            return response

        self.send.side_effect = send

    def test_exchange_and_replay(self):
        state = self.login()
        cookie = self.client.cookies["gmail_oauth_session"]
        session = json.loads(self.storage.set.call_args.args[1])
        self.mock_tokens()
        params = {"state": state, "code": "test-code"}
        result = self.client.get(self.callback, params=params)
        self.assertEqual(result.status_code, 200)
        self.assertNotIn("fake-token", result.text)
        self.assertNotIn("gmail_oauth_session", self.client.cookies)
        body = parse_qs(self.send.call_args.args[0].body)
        self.assertEqual(body["code_verifier"], [session["code_verifier"]])
        self.assertEqual(body["code"], ["test-code"])
        self.client.cookies.set("gmail_oauth_session", cookie)
        self.assertEqual(self.client.get(self.callback, params=params).status_code, 400)
        self.send.assert_called_once()

    def test_invalid_callbacks_never_contact_google(self):
        for extra, status in [
            ({"state": "wrong", "code": "test"}, 400),
            ({"error": "access_denied"}, 403),
            ({}, 400),
        ]:
            params = {"state": self.login(), **extra}
            self.assertEqual(self.client.get(self.callback, params=params).status_code, status)
        state = self.login()
        self.storage.getdel.side_effect = lambda key: None
        params = {"state": state, "code": "test"}
        self.assertEqual(self.client.get(self.callback, params=params).status_code, 400)
        self.send.assert_not_called()

    def test_redis_unavailable(self):
        self.storage.set.side_effect = RedisConnectionError()
        self.assertEqual(self.client.get("/auth/google/login").status_code, 503)
        self.send.assert_not_called()

    def sign_in(self):
        self.mock_tokens()
        params = {"state": self.login(), "code": "test-code"}
        self.assertEqual(self.client.get(self.callback, params=params).status_code, 200)

    def connect_params(self):
        response = self.client.get("/auth/google/connect")
        self.assertEqual(response.status_code, 302)
        params = parse_qs(urlsplit(response.headers["location"]).query)
        self.assertEqual(params["scope"], [google_oauth_service.GMAIL_SCOPE])
        self.assertEqual(params["access_type"], ["offline"])
        return {"state": params["state"][0], "code": "gmail-code"}

    def test_login_link_and_logout(self):
        self.assertEqual(self.client.get("/auth/google/connect").status_code, 401)
        self.sign_in()
        profile = self.client.get("/auth/google/me").json()
        self.assertEqual(profile["email"], "alice@example.com")
        self.assertNotIn("google_sub", profile)
        with patch.object(google_oauth_service.requests.Session, "get") as gmail:
            gmail.return_value.json.return_value = {"emailAddress": "alice@gmail.com"}
            response = self.client.get(self.callback, params=self.connect_params())
            self.assertEqual(response.status_code, 200, response.text)
        account = self.db.scalar(select(EmailAccount))
        self.assertEqual(account.user_id, profile["id"])
        self.assertNotIn(b"fake-refresh", account.encrypted_refresh_token)
        self.assertEqual(Fernet(self.key).decrypt(account.encrypted_refresh_token), b"fake-refresh")
        data = self.client.get(f"/users/{profile['id']}/email-accounts").json()
        self.assertNotIn("encrypted_refresh_token", data[0])
        self.assertEqual(self.client.post("/auth/google/logout").status_code, 200)
        self.assertEqual(self.client.get("/auth/google/me").status_code, 401)
        self.assertEqual(self.client.get(f"/users/{profile['id']}").status_code, 401)

    def test_invalid_nonce_and_unverified_address(self):
        self.mock_tokens()
        for change in [{"nonce": "wrong"}, {"email_verified": False}]:
            state = self.login()
            self.identity.return_value.update(change)
            response = self.client.get(self.callback, params={"state": state, "code": "test"})
            self.assertEqual(response.status_code, 403)
        self.assertIsNone(self.db.scalar(select(User)))

    def test_other_profile_and_changed_session(self):
        self.sign_in()
        other = User(email="bob@example.com", name="Bob", google_sub="user-2")
        self.db.add(other)
        self.db.commit()
        self.assertEqual(self.client.get(f"/users/{other.id}").status_code, 403)
        params = self.connect_params()
        self.client.cookies.delete("app_session")
        self.assertEqual(self.client.get(self.callback, params=params).status_code, 401)
        self.send.assert_called_once()

    def test_no_automatic_link_by_email(self):
        self.db.add(User(email="alice@example.com", name="Alice"))
        self.db.commit()
        self.mock_tokens()
        params = {"state": self.login(), "code": "test"}
        self.assertEqual(self.client.get(self.callback, params=params).status_code, 409)
        self.assertIsNone(self.db.scalar(select(User)).google_sub)


    def test_google_email_scope_alias(self):
        self.mock_tokens("openid email https://www.googleapis.com/auth/userinfo.email")
        params = {"state": self.login(), "code": "test"}
        self.assertEqual(self.client.get(self.callback, params=params).status_code, 200)
        self.identity.assert_called_once()

    def test_unexpected_scope_is_rejected(self):
        self.mock_tokens("openid email unexpected")
        params = {"state": self.login(), "code": "test"}
        self.assertEqual(self.client.get(self.callback, params=params).status_code, 502)
        self.identity.assert_not_called()
