#!/usr/bin/env python3
"""User terms-of-use consent gate for sensitive victim archives (Arolsen Archives, holocaust.cz).

Ported from rodokmen-skill #123/#124 (`souhlas.py`). Without recorded user consent in an interactive
terminal, tools exit with code 4 and make no network calls. Consent expires after 30 days or if the
terms text changes.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time

VALIDITY_S = 30 * 24 * 3600
EXIT_CODE = 4


def _state_dir() -> str:
    return (
        os.environ.get("CONSENT_STATE")
        or os.environ.get("SOUHLAS_STAV")
        or os.path.join(
            os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".cache"),
            "genealogy_consent",
        )
    )


def _fingerprint(terms: str) -> str:
    return hashlib.sha256(terms.encode("utf-8")).hexdigest()[:16]


def has_consent(key: str, terms: str) -> bool:
    try:
        with open(os.path.join(_state_dir(), key + ".json"), encoding="utf-8") as fh:
            data = json.load(fh)
        return (
            data.get("fingerprint") == _fingerprint(terms)
            and -300 < time.time() - float(data.get("ts", 0)) < VALIDITY_S
        )
    except (OSError, ValueError, TypeError):
        return False


def require_consent(key: str, portal_name: str, terms: str, command_hint: str) -> None:
    """Exit with code 4 when the user has not recorded consent for `key`."""
    if has_consent(key, terms):
        return
    sys.stderr.write(
        f"{portal_name} requires accepting its terms of use (sensitive victim records). "
        f"Nothing was downloaded.\n"
        f"The user must run `{command_hint}` in an interactive terminal and type 'yes'/'ano'. "
        f"Agents must never accept terms on the user's behalf.\n"
    )
    sys.exit(EXIT_CODE)


def _is_tty() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def confirm_consent(key: str, portal_name: str, terms: str, url: str, command_hint: str) -> None:
    """Display terms and record consent only in an interactive terminal when the user types yes/ano."""
    if not _is_tty():
        sys.stderr.write(
            f"Consent can only be recorded in an interactive terminal. Run `{command_hint}` yourself.\n"
        )
        sys.exit(EXIT_CODE)
    print(f"{portal_name} — terms of use:\n\n{terms}\n\nTerms URL: {url}\n")
    ans = input("Do you accept these terms and take responsibility for handling these records? (yes/ano): ").strip().lower()
    if ans not in ("yes", "ano"):
        print("Consent not recorded.")
        sys.exit(EXIT_CODE)
    d = _state_dir()
    os.makedirs(d, exist_ok=True)
    target = os.path.join(d, key + ".json")
    tmp = target + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(
            {
                "portal": portal_name,
                "ts": time.time(),
                "date": time.strftime("%Y-%m-%d"),
                "fingerprint": _fingerprint(terms),
            },
            fh,
        )
    os.replace(tmp, target)
    print(f"Consent recorded (valid 30 days): {target}")
