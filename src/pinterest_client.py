import base64
import os
import time
import requests


class PinterestClient:
    def __init__(self, access_token: str | None = None, env: str | None = None):
        self.access_token = (access_token or os.environ.get("PINTEREST_ACCESS_TOKEN", "")).strip()
        self.env = (env or os.environ.get("PINTEREST_ENV", "sandbox")).strip().lower()
        self.base_url = (
            "https://api-sandbox.pinterest.com/v5"
            if self.env == "sandbox"
            else "https://api.pinterest.com/v5"
        )

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
        }

    def _request_with_backoff(self, method: str, endpoint: str, **kwargs) -> dict:
        url = f"{self.base_url}{endpoint}"
        for attempt in range(5):
            resp = requests.request(method, url, headers=self._headers(), timeout=45, **kwargs)
            if resp.status_code in (429, 500, 502, 503, 504):
                time.sleep(2 ** attempt)
                continue
            if not resp.ok:
                raise RuntimeError(f"Pinterest API {resp.status_code}: {resp.text}")
            return resp.json()
        raise RuntimeError(f"Pinterest API failed after retries for {endpoint}")

    def create_image_pin(
        self,
        board_id: str,
        title: str,
        description: str,
        alt_text: str,
        link: str,
        image_path: str,
    ) -> dict:
        with open(image_path, "rb") as f:
            b64_data = base64.b64encode(f.read()).decode("utf-8")

        payload = {
            "board_id": str(board_id).strip(),
            "title": title[:100],
            "description": description[:800],
            "alt_text": alt_text[:500],
            "link": link,
            "media_source": {
                "source_type": "image_base64",
                "content_type": "image/png",
                "data": b64_data,
            },
        }
        return self._request_with_backoff("POST", "/pins", json=payload)

    def refresh_access_token(self, client_id: str, client_secret: str, refresh_token: str) -> dict:
        basic_auth = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
        resp = requests.post(
            f"{self.base_url}/oauth/token",
            headers={
                "Authorization": f"Basic {basic_auth}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
            timeout=30,
        )
        if not resp.ok:
            raise RuntimeError(f"Token refresh failed ({resp.status_code}): {resp.text}")
        return resp.json()
