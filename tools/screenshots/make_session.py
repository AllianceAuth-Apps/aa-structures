"""Create or delete a login session for taking screenshots.

Run inside the Django shell of the dev site, e.g.:

    python manage.py shell < make_session.py
    SCREENSHOT_USER=admin python manage.py shell < make_session.py
    DELETE_SESSION=1 python manage.py shell < make_session.py

The session belongs to a superuser, so all structures are visible
and no EVE SSO login is needed. Without SCREENSHOT_USER the first active superuser
with a main character is used, which the public customs offices page needs.
Creating a new session deletes the previous one. The session key is stored
in the repo's .temp/screenshots/session.json, which is gitignored
and must never be committed.
"""

import json
import os
from importlib import import_module
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User

import structures

DARK_THEME = "allianceauth.theme.darkly.auth_hooks.DarklyThemeHook"

out_dir = Path(structures.__file__).resolve().parents[1] / ".temp" / "screenshots"
session_file = out_dir / "session.json"
engine = import_module(settings.SESSION_ENGINE)

if os.environ.get("DELETE_SESSION"):
    data = json.loads(session_file.read_text())
    engine.SessionStore(session_key=data["session_key"]).delete()
    session_file.unlink()
    print("Session deleted")
else:
    superusers = User.objects.filter(is_superuser=True, is_active=True)
    if username := os.environ.get("SCREENSHOT_USER"):
        user = superusers.get(username=username)
    else:
        user = (
            superusers.filter(profile__main_character__isnull=False)
            .order_by("pk")
            .first()
        )
        if not user:
            raise SystemExit("No active superuser with a main character found")

    if session_file.exists():  # only one session at a time
        old = json.loads(session_file.read_text())
        engine.SessionStore(session_key=old["session_key"]).delete()

    session = engine.SessionStore()
    session["_auth_user_id"] = str(user.pk)
    session["_auth_user_backend"] = settings.AUTHENTICATION_BACKENDS[0]
    session["_auth_user_hash"] = user.get_session_auth_hash()
    session["THEME"] = DARK_THEME  # AA only applies the user's theme on SSO login
    session.create()

    out_dir.mkdir(parents=True, exist_ok=True)
    session_file.write_text(
        json.dumps(
            {
                "cookie_name": settings.SESSION_COOKIE_NAME,
                "session_key": session.session_key,
            }
        )
    )
    print(f"Session created for user {user.username}, stored in {session_file}")
