# Google Calendar setup (one time, about 10 minutes)

Study Hub writes your deadlines to its own **School** calendar in Google Calendar. Notion Calendar
reads Google Calendar, so the events show up there too. Sync is one-way: edit in Study Hub, not in
Google.

The app asks Google for one permission only, `calendar.app.created`: "Make secondary Google
calendars, and see, create, change, and delete events on them." It can create its own calendars
and manage them. Google refuses any change to your personal calendar or anything else it did not
create.

Do this on your PC, signed in to the Google account whose calendar Notion Calendar shows.
Google renames console menus now and then; if a name below doesn't match, look for the nearest one.

## 1. Create a Google Cloud project

1. Open https://console.cloud.google.com/ and accept the terms if asked.
2. Project picker (top left) > **New project**. Name it `Study Hub`. No organization needed. **Create**, then select it.

No billing account is needed. The Calendar API is free at this volume.

## 2. Turn on the Calendar API

1. Menu > **APIs & Services** > **Library**.
2. Search for **Google Calendar API**, open it, press **Enable**.

## 3. Set up the consent screen (Google Auth Platform)

1. Menu > **APIs & Services** > **OAuth consent screen** (it may open as **Google Auth Platform**). Press **Get started** if shown.
2. **App information**: app name `Study Hub`, support email = your address.
3. **Audience**: **External**.
4. **Contact information**: your address. Agree to the policy, **Create**.
5. **Audience** page > **Test users** > **Add users** > your own Gmail address > **Save**.
6. **Data access** page > **Add or remove scopes** > paste `https://www.googleapis.com/auth/calendar.app.created` into "Manually add scopes" > **Add to table** > **Update** > **Save**.

## 4. Create the desktop client and download it

1. **Clients** page (or **APIs & Services** > **Credentials**) > **Create client**.
2. Application type: **Desktop app**. Name: `Study Hub desktop`. **Create**.
3. **Download JSON**. Save it in the repo as:

   ```
   config\google_client_secret.json
   ```

   This file is git-ignored. Never commit it or paste it anywhere.

## 5. Sign in once

```powershell
pip install -r requirements.txt
python cli.py calendar auth
```

A browser tab opens. Pick your account. Google will say **"Google hasn't verified this app"**: that
is expected for a personal app. Choose **Continue** (under **Advanced** if needed) and allow access.
The token is saved to `data\google_token.json` (git-ignored).

**About the 7-day sign-out:** while the app's publishing status is **Testing**, Google expires the
sign-in after 7 days and the dashboard will say "Google sign-in expired". Either run
`python cli.py calendar auth` again when that happens, or on the **Audience** page press
**Publish app** (status "In production"). For a personal app nobody else uses, publishing needs no
review; you just keep seeing the "unverified app" warning when you sign in.

## 6. Test, then sync for real

1. Start the dashboard: `python cli.py serve --open`, go to **Tracker**.
2. **Preview changes**: shows what would be added, updated or removed. Writes nothing.
3. **Sync to test calendar**: creates a calendar called **Study Hub TEST (safe to delete)** and
   fills it. Check a few events in Google Calendar or Notion Calendar: right day, right time,
   all-day items on the right date.
4. Edit one assignment's due date in Study Hub, sync to the test calendar again, and check the
   event moved (no second copy appears).
5. **Sync to School** unlocks after one clean test sync. It creates the **School** calendar.
6. Delete the test calendar in Google Calendar (Settings > the calendar > Remove calendar) once you're happy.

The command line does the same: `python cli.py calendar sync --dry-run`, `--test`, `--real`.

## In Notion Calendar

New Google calendars appear on their own. If **School** doesn't show, open Notion Calendar
settings > your Google account and tick **School**.

## Notes

- If you already have a calendar called "School", rename one of them, or set a different
  `calendar_name` under `[calendar]` in `config/local.toml`.
- Changing settings such as reminders makes the next sync update every event once. That is normal.
- To start over: delete the School calendar in Google; the next sync makes a new one and refills it.
- To stop using it: https://myaccount.google.com/permissions > Study Hub > Remove access.
