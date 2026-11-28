"""Who may use the app: Google sign-in plus a list of allowed email addresses.

Google handles the passwords; we only check who signed in. The settings are in
frontend/.streamlit/secrets.toml (see secrets.toml.example next to it).

Without that file the app is open, which is what you want on your own computer.
A deployment sets REQUIRE_LOGIN=1 (docker-compose.yml does), so a missing file locks the app instead of opening it.
"""

import os

import streamlit as st


def require_allowed_user() -> None:
    """Stops the page here unless the visitor may use the app. Call before showing or loading anything."""
    if not _is_configured():
        if os.environ.get("REQUIRE_LOGIN"):
            st.error("Sign-in is not configured, so the app is locked.")
            st.stop()
        return

    if not st.user.is_logged_in:
        st.title("Airport Investment Agent")
        st.button("Sign in with Google", on_click=st.login, type="primary")
        st.stop()

    email = str(st.user.get("email", "")).lower()
    allowed = {address.lower() for address in st.secrets.get("allowed_emails", [])}
    if st.user.get("email_verified") is not True or email not in allowed:
        st.error(f"{email} does not have access to this app.")
        st.button("Sign out", on_click=st.logout)
        st.stop()


def show_signed_in_user() -> None:
    """Who is signed in, with a sign-out button. Shows nothing when sign-in is off."""
    if _is_configured():
        st.caption(f"Signed in as {st.user.email}")
        st.button("Sign out", on_click=st.logout)


def _is_configured() -> bool:
    try:
        return "auth" in st.secrets
    except FileNotFoundError:   # there is no secrets.toml
        return False
