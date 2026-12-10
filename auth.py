# Login and roles of the website.
# visitor: only statistics, no names.  staff: names, results and patient pages.
# admin: like staff, and the box "Behind this page". The accounts are in the table app_users

import functools

from flask import Blueprint, abort, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

from queries import find_account

bp = Blueprint("auth", __name__)


def find_user(username, password):
    # the account with this name if the password is right, else None
    account = find_account(username)
    if account and check_password_hash(account["password_hash"], password):
        return {"username": account["username"], "name": account["full_name"], "role": account["role"]}
    return None


def current_user():
    # the user of this request, None for a visitor
    if "user" in session:
        return session["user"]
    if "api_user" not in g:
        sent = request.authorization
        if sent and sent.type == "basic" and sent.username:
            g.api_user = find_user(sent.username, sent.password or "")
        else:
            g.api_user = None
    return g.api_user


# search fields without names of persons, a visitor can use them
PUBLIC_FIELDS = ("analysis", "diagnosis", "department", "loinc")


def names_allowed():
    # names and single results are only shown after a login
    return current_user() is not None


def search_is_public(term, filters):
    # a visitor can only search in fields without names, and not for one doctor or technician
    if "doctor" in filters or "technician" in filters:
        return False
    return not term or filters.get("field") in PUBLIC_FIELDS


def login_required(view):
    # decorator: pages with patients need a login (the API answers with error 401)
    @functools.wraps(view)
    def checked(*args, **kwargs):
        if current_user() is None:
            if request.blueprint == "api":
                abort(401, "Log in first, or send the name and the password of an account (curl -u name).")
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)
    return checked


@bp.route("/login", methods=["GET", "POST"])
def login():
    target = request.values.get("next", "")
    if not target.startswith("/") or target.startswith("//"):  # only pages of this website
        target = url_for("pages.home")
    error = None
    if request.method == "POST":
        user = find_user(request.form.get("username", "").strip(), request.form.get("password", ""))
        if user:
            session.clear()  # start a new session for the new user
            session["user"] = user
            # remember the user name for 30 days so the field is filled next time (never the password)
            response = redirect(target)
            response.set_cookie("last_user", user["username"], max_age=30 * 24 * 3600, httponly=True, samesite="Lax")
            return response
        error = "The user name or the password is not right."
    return render_template("login.html", next=target, error=error)


@bp.route("/logout")
def logout():
    session.pop("user", None)
    return redirect(url_for("pages.home"))
