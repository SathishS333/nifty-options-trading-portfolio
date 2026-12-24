"""
Project 5 - Step 1 : Daily Kite login helper
=============================================

WHAT THIS SCRIPT DOES (run it once every trading morning, before the main script)
  1. Opens your private credentials text file and reads your API key and API secret.
  2. Asks you to paste the request_token (the short code you copy from the browser
     address bar after you log in through the Kite login link and authorize the app).
  3. Sends the API key, the request_token and a checksum made with your API secret
     to Zerodha, and receives today's access_token back.
  4. Checks the access_token really works (asks Zerodha for your profile).
  5. Saves the access_token into the SAME credentials file, replacing yesterday's.

WHAT THIS SCRIPT NEVER DOES
  - It never places, modifies or cancels any order.
  - It never prints your API secret or your access_token on the screen.
  - It never touches the file until Zerodha has accepted the request_token AND the
    new access_token has passed the profile check. If anything fails, the file is
    left exactly as it was.

BEFORE THE FIRST RUN (one time only)
  - In a terminal:   python -m pip install kiteconnect
  - Make sure the credentials text file exists in the folder set below, with
    these lines (the last line may stay empty - this script fills it):

        api_key = your real api key
        api_secret = your real api secret
        access_token =

HOW TO RUN
  python kite_login_helper.py
  (Optional, for testing only:  python kite_login_helper.py "C:\\some\\other\\folder")

BEFORE YOU PUSH THIS SCRIPT TO GITHUB
  The folder path below is private. Replace it with something harmless
  (for example r"PUT_YOUR_PRIVATE_CREDENTIALS_FOLDER_HERE") before pushing.
"""

import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

# =============================================================================
# SETTINGS  (the only part you may need to edit)
# =============================================================================
CREDENTIALS_FOLDER = r"PUT_YOUR_PRIVATE_CREDENTIALS_FOLDER_HERE"
CREDENTIALS_FILE_NAME = "kite_credentials.txt"
# =============================================================================

# India has no daylight-saving time, so a fixed +05:30 offset is always correct.
IST = timezone(timedelta(hours=5, minutes=30))

# Lines this script is allowed to write. Everything else in the file is left alone.
KEY_API_KEY = "api_key"
KEY_API_SECRET = "api_secret"
KEY_ACCESS_TOKEN = "access_token"
KEY_TOKEN_TIME = "token_generated_at"
MANAGED_KEYS = (KEY_ACCESS_TOKEN, KEY_TOKEN_TIME)

# If a value looks like one of these, you have not replaced the placeholder yet.
PLACEHOLDER_HINTS = ("your", "_here", "here_", "placeholder", "paste", "example", "<", ">")


class HelperError(Exception):
    """A problem we can explain to the user in plain words."""

    def __init__(self, message, file_may_have_changed=False):
        super().__init__(message)
        self.file_may_have_changed = file_may_have_changed


# -----------------------------------------------------------------------------
# Reading the credentials file
# -----------------------------------------------------------------------------
def parse_line(line):
    """Return (key, value) for a 'key = value' line, or None for blank/comment/other lines."""
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or "=" not in stripped:
        return None
    key, _, value = stripped.partition("=")
    key = key.strip().lower()
    value = value.strip().strip('"').strip("'").strip()
    return key, value


def read_credentials(path):
    """
    Read the credentials file.
    Returns (raw_lines, values_dict). raw_lines keeps the file exactly as it is so we can
    write it back with only our own lines changed.
    """
    try:
        # utf-8-sig quietly removes the invisible marker Windows Notepad sometimes adds.
        text = Path(path).read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise HelperError(f"Credentials file not found:\n  {path}")
    except UnicodeDecodeError:
        raise HelperError(
            "The credentials file is not plain text (UTF-8). Open it in Notepad, "
            "choose File > Save As, set Encoding to UTF-8, and save again."
        )
    except OSError as exc:
        raise HelperError(f"Could not open the credentials file: {exc}")

    raw_lines = text.splitlines()
    values = {}
    seen_counts = {}
    for line in raw_lines:
        parsed = parse_line(line)
        if parsed is None:
            continue
        key, value = parsed
        seen_counts[key] = seen_counts.get(key, 0) + 1
        values[key] = value

    for key in (KEY_API_KEY, KEY_API_SECRET):
        if seen_counts.get(key, 0) > 1:
            raise HelperError(
                f"The line '{key} = ...' appears more than once in the credentials file. "
                "Keep only one, so there is no doubt which value is correct."
            )
    return raw_lines, values


def check_key_and_secret(values):
    """Make sure api_key and api_secret are present and not placeholders."""
    for key in (KEY_API_KEY, KEY_API_SECRET):
        value = values.get(key, "")
        if not value:
            raise HelperError(f"'{key}' is missing or empty in the credentials file.")
        if any(ch.isspace() for ch in value):
            raise HelperError(
                f"'{key}' contains a space. Copy it again from the developer console "
                "with no spaces before, inside or after it."
            )
        lowered = value.lower()
        if any(hint in lowered for hint in PLACEHOLDER_HINTS):
            raise HelperError(
                f"'{key}' still looks like a placeholder, not a real value. "
                "Type your real value into the credentials file."
            )
    return values[KEY_API_KEY], values[KEY_API_SECRET]


# -----------------------------------------------------------------------------
# Reading the request_token the user pastes
# -----------------------------------------------------------------------------
def extract_request_token(raw):
    """
    Accept either the bare token, or the whole address-bar text such as
    http://127.0.0.1/?request_token=abc123&action=login&status=success
    and return just the token.
    """
    text = (raw or "").strip().strip('"').strip("'").strip()
    if not text:
        raise HelperError("Nothing was pasted. Paste the request_token and press Enter.")

    if "request_token=" in text:
        query = urlparse(text).query if "?" in text else text
        params = parse_qs(query)
        status = (params.get("status") or [None])[0]
        if status and status.lower() != "success":
            raise HelperError(
                f"The login address shows status={status}, so the login did not finish "
                "successfully. Repeat the browser login and copy the new address."
            )
        tokens = params.get("request_token") or []
        if not tokens or not tokens[0]:
            raise HelperError("Could not find a request_token in the pasted text.")
        text = tokens[0].strip()
    elif "&" in text:
        # Pasted the token together with the "&action=login&status=success" tail.
        text = text.split("&")[0].strip()

    if not re.fullmatch(r"[A-Za-z0-9]{10,64}", text):
        raise HelperError(
            "That does not look like a request_token (it should be about 32 letters and "
            "numbers, with no spaces or symbols). Copy only the part after 'request_token=' "
            "and before the next '&'."
        )
    return text


# -----------------------------------------------------------------------------
# Writing the new access_token back
# -----------------------------------------------------------------------------
def build_new_lines(raw_lines, access_token, generated_at_text):
    """
    Return the file's lines with access_token and token_generated_at set to the new values.
    All other lines (api_key, api_secret, comments, blank lines) are kept exactly.
    If a managed line appears twice, the extra copy is dropped.
    """
    new_values = {KEY_ACCESS_TOKEN: access_token, KEY_TOKEN_TIME: generated_at_text}
    written = set()
    out = []
    for line in raw_lines:
        parsed = parse_line(line)
        if parsed and parsed[0] in new_values:
            key = parsed[0]
            if key in written:
                continue  # drop a duplicate copy
            out.append(f"{key} = {new_values[key]}")
            written.add(key)
        else:
            out.append(line)
    for key in MANAGED_KEYS:  # add any line that was not in the file at all
        if key not in written:
            out.append(f"{key} = {new_values[key]}")
    return out


def save_credentials_safely(path, new_lines):
    """
    Write to a temporary file first, then swap it in. If the computer stops half-way,
    the original file is still complete.
    """
    path = Path(path)
    temp_path = path.with_name(path.name + ".tmp")
    text = "\n".join(new_lines) + "\n"
    try:
        with open(temp_path, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except OSError as exc:
        try:
            if temp_path.exists():
                temp_path.unlink()
        except OSError:
            pass
        raise HelperError(
            f"Could not save the credentials file ({exc}). Close the file if it is open "
            "in another program (Notepad, VS Code) and run this script again."
        )


def verify_saved(path, api_key, api_secret, access_token):
    """Read the file back and confirm all three values are exactly right."""
    _, values = read_credentials(path)
    problems = []
    if values.get(KEY_API_KEY) != api_key:
        problems.append("api_key changed")
    if values.get(KEY_API_SECRET) != api_secret:
        problems.append("api_secret changed")
    if values.get(KEY_ACCESS_TOKEN) != access_token:
        problems.append("access_token was not saved correctly")
    if problems:
        raise HelperError(
            "Safety check after saving failed: " + "; ".join(problems) + ".\n"
            "Open the credentials file and check it before running anything else.",
            file_may_have_changed=True,
        )


# -----------------------------------------------------------------------------
# Talking to Zerodha
# -----------------------------------------------------------------------------
def get_access_token(api_key, api_secret, request_token):
    """
    Exchange the request_token for an access_token and prove it works.
    Returns (access_token, user_id, user_name).
    """
    try:
        from kiteconnect import KiteConnect
        from kiteconnect import exceptions as kite_exceptions
    except ImportError:
        raise HelperError(
            "The 'kiteconnect' package is not installed. Run this once in a terminal:\n"
            "  python -m pip install kiteconnect\n"
            "(use the same python.exe that you use to run this script)."
        )

    kite = KiteConnect(api_key=api_key)
    try:
        session = kite.generate_session(request_token, api_secret=api_secret)
    except kite_exceptions.KiteException as exc:
        raise HelperError(
            f"Zerodha did not accept the login ({type(exc).__name__}: {exc}).\n"
            "Most common reasons:\n"
            "  - the request_token is older than about 2 minutes, or was already used once\n"
            "    -> repeat the browser login and paste the NEW code straight away\n"
            "  - the api_secret in the credentials file is wrong\n"
            "  - the api_key in the credentials file is wrong, or belongs to a different app"
        )
    except Exception as exc:  # network problems come through as ordinary errors
        raise HelperError(
            f"Could not complete the request to Zerodha ({type(exc).__name__}). "
            "Check your internet connection and try again. If the request_token is more "
            "than 2 minutes old, repeat the browser login to get a new one."
        )

    access_token = session.get("access_token") if isinstance(session, dict) else None
    if not access_token or not isinstance(access_token, str):
        raise HelperError("Zerodha replied without an access_token. Nothing was saved.")

    # Prove the new access_token works before we trust it.
    kite.set_access_token(access_token)
    try:
        profile = kite.profile()
    except Exception as exc:
        raise HelperError(
            f"Zerodha gave a token, but it failed the profile check ({type(exc).__name__}). "
            "Nothing was saved. Please try the whole login again."
        )
    user_id = (profile or {}).get("user_id") or session.get("user_id") or "unknown"
    user_name = (profile or {}).get("user_name") or session.get("user_name") or ""
    return access_token, user_id, user_name


# -----------------------------------------------------------------------------
# Main
# -----------------------------------------------------------------------------
def run(folder, file_name):
    credentials_path = Path(folder) / file_name

    print("=" * 62)
    print(" Kite daily login helper")
    print("=" * 62)

    # Step 1: check everything we can BEFORE asking for the short-lived token,
    # so no time is wasted on a mistake that could have been caught earlier.
    raw_lines, values = read_credentials(credentials_path)
    api_key, api_secret = check_key_and_secret(values)
    print("Credentials file found, api_key and api_secret look filled in.")
    try:
        import kiteconnect  # noqa: F401
    except ImportError:
        raise HelperError(
            "The 'kiteconnect' package is not installed. Run this once in a terminal:\n"
            "  python -m pip install kiteconnect"
        )
    print()
    print("Now log in through your Kite login link in the browser, authorize the app,")
    print("then copy the request_token from the address bar (or the whole address).")
    print("The code only lives for about 2 minutes, so paste it straight away.")
    print()

    # Step 2: ask for the request_token.
    pasted = input("Paste request_token here and press Enter: ")
    request_token = extract_request_token(pasted)

    # Step 3: exchange it for today's access_token and prove it works.
    print("Contacting Zerodha ...")
    access_token, user_id, user_name = get_access_token(api_key, api_secret, request_token)

    # Step 4: save and double-check.
    generated_at = datetime.now(IST).isoformat(timespec="seconds")
    new_lines = build_new_lines(raw_lines, access_token, generated_at)
    save_credentials_safely(credentials_path, new_lines)
    verify_saved(credentials_path, api_key, api_secret, access_token)

    print()
    print("SUCCESS")
    print(f"  Logged in as : {user_id} {('(' + user_name + ')') if user_name else ''}".rstrip())
    print(f"  Saved at     : {generated_at} (India time)")
    print("  Today's access_token is saved in your credentials file.")
    print("  It is valid for today only; Zerodha clears it overnight.")
    print("  You can now start the main trading script.")


def main(argv):
    folder = argv[1] if len(argv) > 1 else CREDENTIALS_FOLDER
    try:
        run(folder, CREDENTIALS_FILE_NAME)
    except HelperError as exc:
        print()
        if exc.file_may_have_changed:
            print("STOPPED - the credentials file may have been changed.")
        else:
            print("STOPPED - nothing was changed in your credentials file.")
        print(str(exc))
        return 1
    except (KeyboardInterrupt, EOFError):
        print()
        print("Cancelled - nothing was changed in your credentials file.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))