import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError
from requests import Response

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
        sessions = {}
        self.storage.set.side_effect = lambda key, value, ex: sessions.update({key: value})
        self.storage.getdel.side_effect = lambda key: sessions.pop(key, None)
        self.send = self.enterContext(patch("requests.adapters.HTTPAdapter.send"))
        self.callback = "/auth/google/callback"

    def login(self):
        response = self.client.get("/auth/google/login")
        self.assertEqual(response.status_code, 302)
        params = parse_qs(urlsplit(response.headers["location"]).query)
        self.assertEqual(params["code_challenge_method"], ["S256"])
        self.assertEqual(params["scope"], ["https://www.googleapis.com/auth/gmail.readonly"])
        self.assertEqual(params["redirect_uri"], ["http://127.0.0.1:8000" + self.callback])
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertEqual(self.storage.set.call_args.kwargs["ex"], 600)
        return params["state"][0]

    def test_exchange_and_replay(self):
        state = self.login()
        cookie = self.client.cookies["gmail_oauth_session"]
        session = json.loads(self.storage.set.call_args.args[1])
        response = Response()
        response.status_code = 200
        response._content = b'{"access_token":"fake-token","token_type":"Bearer"}'

        def send(request, **kwargs):
            response.request = request
            response.url = request.url
            return response

        self.send.side_effect = send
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
