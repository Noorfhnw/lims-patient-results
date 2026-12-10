#!/usr/bin/env python3
# Final assignment: Flask website for my LIMS database
#
# flask --app app setup     run this once, it creates the read-only MySQL user for the website
# python3 app.py            starts the website, then open http://127.0.0.1:5002
# flask --app app dump      writes the database dump lims_dump.sql
#
# The other files: pages.py (the pages), api.py (REST API), auth.py (login and roles), queries.py (all SQL)

import configparser
import getpass
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

import click
import pymysql
from flask import Flask, current_app, g, jsonify, render_template, request
from flask.json.provider import DefaultJSONProvider

import api
import auth
import pages
from queries import SEARCH_FIELDS, mysql

FOLDER = Path(__file__).resolve().parent
DUMP_FILE = FOLDER / "lims_dump.sql"
CREDENTIALS = FOLDER / "instance" / "web_user.cnf"  # password of the web user, the folder is not in git
DATABASE = "Laboratory_Information_Management_System"
WEB_ROLE = "report_reader"
WEB_USER = "report_user"
PORT = 5002  # 5000 is already used on my Mac


class JSONProvider(DefaultJSONProvider):
    # dates in the JSON as text like 2026-10-12 14:30 (Flask would write "Mon, 12 Oct 2026 14:30:00 GMT")
    @staticmethod
    def default(value):
        if isinstance(value, datetime):
            return value.isoformat(sep=" ", timespec="minutes")
        if isinstance(value, date):
            return value.isoformat()
        return DefaultJSONProvider.default(value)


def create_app():
    # builds the website: settings, database, pages, API, commands and error pages
    app = Flask(__name__)
    app.json = JSONProvider(app)
    app.config["PAGE_SIZE"] = 25  # hits per page
    app.config["SHOW_TRACE"] = True  # show the box "Behind this page" (only the admin sees it)

    # Flask-MySQL opens one connection per request, with the login from web_user.cnf
    config = configparser.ConfigParser(interpolation=None)
    config.read(CREDENTIALS, encoding="utf-8")
    login = config["client"] if config.has_section("client") else {}
    app.config["MYSQL_DATABASE_HOST"] = login.get("host", "localhost")
    app.config["MYSQL_DATABASE_PORT"] = int(login.get("port", 3306))
    app.config["MYSQL_DATABASE_USER"] = login.get("user")
    app.config["MYSQL_DATABASE_PASSWORD"] = login.get("password")
    app.config["MYSQL_DATABASE_DB"] = DATABASE
    app.config["MYSQL_DATABASE_CHARSET"] = "utf8mb4"
    mysql.init_app(app)
    # the key that signs the session cookie of the login
    app.secret_key = config.get("flask", "secret_key", fallback=None) or secrets.token_hex(32)

    app.register_blueprint(pages.bp)
    app.register_blueprint(auth.bp)
    app.register_blueprint(api.bp)  # everything under /api
    app.cli.add_command(setup_command)
    app.cli.add_command(dump_command)

    # the search form needs the names of the fields
    app.jinja_env.globals["search_fields"] = {key: name for key, (name, condition) in SEARCH_FIELDS.items()}
    app.jinja_env.globals["public_fields"] = auth.PUBLIC_FIELDS
    app.context_processor(trace_for_templates)
    app.after_request(add_sql_headers)

    for code in (400, 401, 404, 405, 500):
        app.register_error_handler(code, show_error)
    app.register_error_handler(pymysql.MySQLError, database_error)
    return app


# ---------- setup: flask --app app setup ----------

READABLE_TABLES = ["patients", "lab_orders", "order_items", "samples", "measurements", "results", "instruments",
                   "analyses", "loinc_codes", "uniprot_proteins", "chebi_compounds",
                   "analysis_proteins", "analysis_compounds", "diagnoses", "order_diagnoses", "units",
                   "doctors", "technicians", "app_users"]


def admin_connection():
    # connect as root. Error 1045 means root has a password, then ask for it
    try:
        return pymysql.connect(host="localhost", user="root", password="", database=DATABASE, charset="utf8mb4")
    except pymysql.OperationalError as error:
        if error.args[0] != 1045:
            raise
        password = getpass.getpass("MySQL root password: ")
        return pymysql.connect(host="localhost", user="root", password=password, database=DATABASE,
                               charset="utf8mb4")


def setup():
    # a role that can only SELECT, and a user with this role
    connection = admin_connection()
    cursor = connection.cursor()
    cursor.execute(f"CREATE ROLE IF NOT EXISTS '{WEB_ROLE}'")
    for table in READABLE_TABLES:
        cursor.execute(f"GRANT SELECT ON {table} TO '{WEB_ROLE}'")

    password = secrets.token_urlsafe(18)
    cursor.execute(f"CREATE USER IF NOT EXISTS '{WEB_USER}'@'localhost' IDENTIFIED BY %s", (password,))
    cursor.execute(f"ALTER USER '{WEB_USER}'@'localhost' IDENTIFIED BY %s", (password,))
    cursor.execute(f"GRANT '{WEB_ROLE}' TO '{WEB_USER}'@'localhost'")
    cursor.execute(f"SET DEFAULT ROLE ALL TO '{WEB_USER}'@'localhost'")
    connection.commit()
    connection.close()

    # save the password in a file that only I can read (mode 600)
    os.makedirs(CREDENTIALS.parent, exist_ok=True)
    file = os.open(CREDENTIALS, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(file, "w", encoding="utf-8") as f:
        f.write("# Login of the web user - keep private, do not hand in.\n"
                f"[client]\nhost = localhost\nport = 3306\nuser = {WEB_USER}\npassword = {password}\n"
                "# Key that signs the cookie of the login.\n"
                f"[flask]\nsecret_key = {secrets.token_hex(32)}\n")
    print(f"SETUP done: role {WEB_ROLE} (read only), user {WEB_USER}@localhost")
    print(f"Login saved in {CREDENTIALS}")
    print("Start the website with:  python3 app.py   (start it again if it is already running)")


def dump():
    # write the whole database into lims_dump.sql with mysqldump
    homebrew = Path("/opt/homebrew/opt/mysql/bin/mysqldump")
    tool = str(homebrew) if homebrew.exists() else shutil.which("mysqldump")
    if not tool:
        sys.exit("mysqldump not found")
    command = [tool, "--user=root", "--databases", DATABASE, "--no-tablespaces",
               "--single-transaction", "--set-gtid-purged=OFF", "--default-character-set=utf8mb4"]
    with tempfile.TemporaryDirectory(dir=DUMP_FILE.parent) as directory:
        candidate = Path(directory) / DUMP_FILE.name
        command.append(f"--result-file={candidate}")
        attempt = subprocess.run(command, capture_output=True, text=True)
        if attempt.returncode:
            if "1045" not in attempt.stderr:
                sys.exit(attempt.stderr.strip() or "mysqldump failed")
            subprocess.run(command + ["--password"], check=True)
        candidate.replace(DUMP_FILE)
    print(f"DUMP done: {DUMP_FILE.name} ({DUMP_FILE.stat().st_size // 1024} kB)")
    print(f"Restore with:  mysql -u root < {DUMP_FILE.name}")


@click.command("setup")
def setup_command():
    """Create the read-only MySQL user of the website."""
    setup()


@click.command("dump")
def dump_command():
    """Write the database into lims_dump.sql."""
    dump()


# ---------- for every request ----------

def trace_for_templates():
    # every template gets the user and the list of SQL statements
    user = auth.current_user()
    show_trace = current_app.config["SHOW_TRACE"] and user is not None and user["role"] == "admin"
    return {"user": user, "show_trace": show_trace, "sql_queries": lambda: g.get("queries", [])}


def add_sql_headers(response):
    # tell the browser how many queries the page needed (only for the admin)
    user = auth.current_user()
    if user is None or user["role"] != "admin":
        return response
    queries = g.get("queries", [])
    response.headers["X-SQL-Queries"] = str(len(queries))
    response.headers["X-SQL-Milliseconds"] = str(round(sum(q["ms"] for q in queries), 1))
    return response


# ---------- errors ----------

def show_error(error):
    # errors of the API are returned as JSON, all others as a page
    if request.path.startswith("/api/"):
        return jsonify(error=error.description), error.code
    return render_template("error.html", code=error.code, message=error.description), error.code


def database_error(error):
    message = (f"The database does not answer ({error.args[-1]}). Is MySQL running, and was "
               "'flask --app app setup' run before the website was started?")
    if request.path.startswith("/api/"):
        return jsonify(error=message), 500
    return render_template("error.html", code=500, message=message), 500


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=PORT, debug=False)
