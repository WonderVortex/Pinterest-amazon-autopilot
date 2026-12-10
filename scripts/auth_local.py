import base64
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
import requests

CLIENT_ID = input("Enter Pinterest App ID (Client ID): ").strip()
CLIENT_SECRET = input("Enter Pinterest App Secret (Client Secret): ").strip()
ENV = input("Environment ('sandbox' for Trial, 'production' for Standard) [sandbox]: ").strip().lower() or "sandbox"

REDIRECT_URI = "http://localhost:8080/callback"
SCOPES = "boards:read,boards:write,pins:read,pins:write,user_accounts:read"
API_BASE = "https://api-sandbox.pinterest.com/v5" if ENV == "sandbox" else "https://api.pinterest.com/v5"

auth_code = None


class CallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        global auth_code
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)
        auth_code = params.get("code", [None])[0]
        self.send_response(200)
        self.send_header("Content-type", "text/html")
        self.end_headers()
        self.wfile.write(b"<h2>Authorized! Close this tab and return to your terminal.</h2>")

    def log_message(self, format, *args):
        return


def main():
    auth_url = (
        "https://www.pinterest.com/oauth/?"
        + urllib.parse.urlencode(
            {
                "client_id": CLIENT_ID,
                "redirect_uri": REDIRECT_URI,
                "response_type": "code",
                "scope": SCOPES,
                "state": "pinterest_affiliate_autopilot",
            }
        )
    )
    print("\n1. Opening browser for Pinterest authorization...")
    print(f"If the browser does not open, visit:\n{auth_url}\n")
    webbrowser.open(auth_url)

    server = HTTPServer(("localhost", 8080), CallbackHandler)
    server.handle_request()

    if not auth_code:
        raise RuntimeError("No authorization code received.")

    basic_auth = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
    resp = requests.post(
        f"{API_BASE}/oauth/token",
        headers={
            "Authorization": f"Basic {basic_auth}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data={
            "grant_type": "authorization_code",
            "code": auth_code,
            "redirect_uri": REDIRECT_URI,
            "continuous_refresh": "true",
        },
        timeout=30,
    )
    resp.raise_for_status()
    tokens = resp.json()

    print("\n=== COPY THESE TO GITHUB REPOSITORY SECRETS ===")
    print(f"PINTEREST_CLIENT_ID     = {CLIENT_ID}")
    print(f"PINTEREST_CLIENT_SECRET = {CLIENT_SECRET}")
    print(f"PINTEREST_ACCESS_TOKEN  = {tokens['access_token']}")
    print(f"PINTEREST_REFRESH_TOKEN = {tokens.get('refresh_token', '')}")
    print(f"PINTEREST_ENV           = {ENV}")

    boards_resp = requests.get(
        f"{API_BASE}/boards",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
        timeout=30,
    )
    if boards_resp.ok:
        items = boards_resp.json().get("items", [])
        if items:
            print("\n=== YOUR PINTEREST BOARDS (COPY ONE ID TO PINTEREST_BOARD_ID SECRET) ===")
            for board in items:
                print(f"- {board['name']} : {board['id']}")
        else:
            print("\nNo boards found yet. Create a board in Pinterest (or Sandbox) and re-run.")
    else:
        print(f"\nCould not list boards ({boards_resp.status_code}): {boards_resp.text}")


if __name__ == "__main__":
    main()
