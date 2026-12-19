"""Google Calendar backend, using Google's official client (google-api-python-client).

Scope: calendar.app.created only ("Make secondary Google calendars, and see, create, change, and
delete events on them"). The app can create its School calendar and manage events there, and
Google refuses any write to calendars it did not create, such as the personal one.

Setup: docs/google-calendar-setup.md. Sign-in happens once on the PC with
`python cli.py calendar auth`, which opens the browser; the token is saved to the data folder
(git-ignored), never into the repository.
"""
from __future__ import annotations

from pathlib import Path

from common.config import ROOT
from tracker.calendar_sync import CalendarError, EventGone, NotConnected, cal_cfg

SCOPES = ["https://www.googleapis.com/auth/calendar.app.created"]


def _paths(cfg: dict) -> tuple[Path, Path]:
    c = cal_cfg(cfg)
    cred = Path(c["credentials_file"]).expanduser()
    cred = cred if cred.is_absolute() else ROOT / cred
    tok = Path(c["token_file"]).expanduser() if c["token_file"] else Path(cfg["paths"]["data_dir"]) / "google_token.json"
    return cred, tok


def connection_status(cfg: dict) -> dict:
    cred, tok = _paths(cfg)
    try:
        import googleapiclient  # noqa: F401
        import google_auth_oauthlib  # noqa: F401
    except ImportError:
        return {"connected": False, "message": "Google client not installed: pip install -r requirements.txt"}
    if not cred.exists():
        return {"connected": False, "message": f"No OAuth client file yet ({cred.name}). See docs/google-calendar-setup.md."}
    if not tok.exists():
        return {"connected": False, "message": "Not signed in. Run: python cli.py calendar auth"}
    return {"connected": True, "message": "Signed in to Google Calendar (app-created calendars only)."}


def authorize(cfg: dict) -> Path:
    """Run the browser sign-in once and save the token. Must run on the PC (opens localhost)."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    cred, tok = _paths(cfg)
    if not cred.exists():
        raise NotConnected(f"Put the OAuth client JSON at {cred} first (docs/google-calendar-setup.md).")
    flow = InstalledAppFlow.from_client_secrets_file(str(cred), SCOPES)
    creds = flow.run_local_server(port=0, open_browser=True)
    tok.parent.mkdir(parents=True, exist_ok=True)
    tok.write_text(creds.to_json(), encoding="utf-8")
    return tok


class GoogleCalendar:
    name = "google"

    def __init__(self, service):
        self.svc = service

    @classmethod
    def from_config(cls, cfg: dict) -> "GoogleCalendar":
        try:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from googleapiclient.discovery import build
        except ImportError:
            raise NotConnected("Google client not installed: pip install -r requirements.txt")
        _, tok = _paths(cfg)
        if not tok.exists():
            raise NotConnected("Not signed in to Google. Run: python cli.py calendar auth")
        creds = Credentials.from_authorized_user_file(str(tok), SCOPES)
        if not creds.valid:
            if creds.expired and creds.refresh_token:
                try:
                    creds.refresh(Request())
                except Exception as e:  # revoked, or the consent screen is in Testing and 7 days passed
                    raise NotConnected(f"Google sign-in expired ({e.__class__.__name__}). "
                                       "Run: python cli.py calendar auth")
                tok.write_text(creds.to_json(), encoding="utf-8")
            else:
                raise NotConnected("Google sign-in is not valid. Run: python cli.py calendar auth")
        return cls(build("calendar", "v3", credentials=creds, cache_discovery=False))

    def _do(self, req):
        from googleapiclient.errors import HttpError

        try:
            return req.execute(num_retries=3)
        except HttpError as e:
            code = getattr(e.resp, "status", 0)
            if code in (404, 410):
                raise EventGone(str(code))
            if code in (401, 403):
                raise CalendarError(f"Google refused ({code}). Only calendars this app created can be written.")
            raise CalendarError(f"Google Calendar error {code}")
        except OSError as e:
            raise CalendarError(f"could not reach Google ({e.__class__.__name__})")

    def create_calendar(self, summary: str, tz: str) -> str:
        cal = self._do(self.svc.calendars().insert(body={
            "summary": summary, "timeZone": tz,
            "description": "Written by Study Hub. Edit assignments in the app, not here."}))
        return cal["id"]

    def calendar_exists(self, cal: str) -> bool:
        try:
            self._do(self.svc.calendars().get(calendarId=cal))
            return True
        except EventGone:
            return False

    def insert(self, cal: str, body: dict) -> str:
        return self._do(self.svc.events().insert(calendarId=cal, body=body))["id"]

    def update(self, cal: str, eid: str, body: dict) -> None:
        ev = self._do(self.svc.events().get(calendarId=cal, eventId=eid))
        if ev.get("status") == "cancelled":
            raise EventGone(eid)  # deleted by hand: recreate rather than resurrect a trashed event
        self._do(self.svc.events().update(calendarId=cal, eventId=eid, body=body))

    def delete(self, cal: str, eid: str) -> None:
        self._do(self.svc.events().delete(calendarId=cal, eventId=eid))

    def find_by_key(self, cal: str, key: str) -> str | None:
        res = self._do(self.svc.events().list(calendarId=cal, privateExtendedProperty=f"studyhub_key={key}",
                                              showDeleted=False, maxResults=5, singleEvents=True))
        items = res.get("items") or []
        return items[0]["id"] if items else None
