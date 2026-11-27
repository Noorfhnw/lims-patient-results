#!/usr/bin/env python3
# Final assignment: Flask website for my LIMS database
#
# python3 app.py --setup    run this once, it creates the read-only MySQL user for the website
# python3 app.py            starts the website, then open http://127.0.0.1:5002
# python3 app.py --dump     writes the database dump lims_dump.sql

import configparser
import getpass
import os
import secrets
import shutil
import subprocess
import sys
import time
from decimal import Decimal
from pathlib import Path

import mysql.connector
from flask import Flask, abort, g, render_template

FOLDER = Path(__file__).resolve().parent
CREDENTIALS = FOLDER / "web_user.cnf"  # password of the web user, this file is not in git
DUMP_FILE = FOLDER / "lims_dump.sql"
DATABASE = "Laboratory_Information_Management_System"
WEB_ROLE = "report_reader"
WEB_USER = "report_user"
PORT = 5002  # 5000 is already used on my Mac
SHOW_TRACE = True  # show the box "Behind this page" with the SQL queries

app = Flask(__name__)


# ---------- setup: python3 app.py --setup ----------

READABLE_TABLES = ["patients", "lab_orders", "order_items", "samples", "measurements", "results", "instruments",
                   "analyses", "loinc_codes", "uniprot_proteins", "chebi_compounds",
                   "analysis_proteins", "analysis_compounds", "diagnoses", "order_diagnoses"]


def admin_connection():
    # connect as root. Error 1045 means root has a password, then ask for it
    try:
        return mysql.connector.connect(host="localhost", user="root", password="", database=DATABASE)
    except mysql.connector.Error as error:
        if error.errno != 1045:
            raise
        password = getpass.getpass("MySQL root password: ")
        return mysql.connector.connect(host="localhost", user="root", password=password, database=DATABASE)


def setup():
    # a role that can only SELECT, and a user with this role
    connection = admin_connection()
    cursor = connection.cursor()
    cursor.execute(f"CREATE ROLE IF NOT EXISTS '{WEB_ROLE}'")
    for table in READABLE_TABLES:
        cursor.execute(f"GRANT SELECT ON {table} TO '{WEB_ROLE}'")
    # of the doctors only the department is shown, not their names -> rights on two columns only
    cursor.execute(f"GRANT SELECT (doctor_id, department) ON doctors TO '{WEB_ROLE}'")

    password = secrets.token_urlsafe(18)
    cursor.execute(f"CREATE USER IF NOT EXISTS '{WEB_USER}'@'localhost' IDENTIFIED BY %s", (password,))
    cursor.execute(f"ALTER USER '{WEB_USER}'@'localhost' IDENTIFIED BY %s", (password,))
    cursor.execute(f"GRANT '{WEB_ROLE}' TO '{WEB_USER}'@'localhost'")
    cursor.execute(f"SET DEFAULT ROLE ALL TO '{WEB_USER}'@'localhost'")
    connection.commit()
    connection.close()

    # save the password in a file that only I can read (mode 600)
    file = os.open(CREDENTIALS, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(file, "w", encoding="utf-8") as f:
        f.write("# Login of the web user - keep private, do not hand in.\n"
                f"[client]\nhost = localhost\nport = 3306\nuser = {WEB_USER}\npassword = {password}\n")
    print(f"SETUP done: role {WEB_ROLE} (read only), user {WEB_USER}@localhost")
    print("Start the website with:  python3 app.py")


def dump():
    # write the whole database into lims_dump.sql with mysqldump
    homebrew = Path("/opt/homebrew/opt/mysql/bin/mysqldump")
    tool = str(homebrew) if homebrew.exists() else shutil.which("mysqldump")
    if not tool:
        sys.exit("mysqldump not found")
    command = [tool, "--user=root", "--databases", DATABASE, "--no-tablespaces",
               "--default-character-set=utf8mb4", f"--result-file={DUMP_FILE}"]
    if subprocess.run(command, capture_output=True).returncode != 0:
        subprocess.run(command + ["--password"], check=True)      # root has a password: mysqldump asks for it
    print(f"DUMP done: {DUMP_FILE.name} ({DUMP_FILE.stat().st_size // 1024} kB)")
    print(f"Restore with:  mysql -u root < {DUMP_FILE.name}")


# ---------- database connection ----------

def db():
    # one database connection per request, Flask keeps it in g
    if "db" not in g:
        if not CREDENTIALS.exists():
            abort(500, f"{CREDENTIALS.name} not found. Run once: python3 app.py --setup")
        config = configparser.ConfigParser(interpolation=None)
        config.read(CREDENTIALS, encoding="utf-8")
        login = config["client"]
        g.db = mysql.connector.connect(host=login["host"], port=int(login["port"]), user=login["user"],
                                       password=login["password"], database=DATABASE, charset="utf8mb4")
    return g.db


@app.teardown_appcontext
def close_db(error=None):
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


def query(sql, params=()):
    # runs a SELECT and returns the rows as a list of dictionaries.
    # What the user typed goes into params (%s) and not into the sql text, because of SQL injection
    cursor = db().cursor(dictionary=True)
    start = time.perf_counter()
    cursor.execute(sql, params)
    rows = cursor.fetchall()
    cursor.close()
    remember_query(sql, params, len(rows), time.perf_counter() - start)
    for row in rows:  # MySQL returns some numbers as Decimal, change them to int or float
        for key, value in row.items():
            if isinstance(value, Decimal):
                row[key] = int(value) if value == int(value) else float(value)
    return rows


def remember_query(sql, params, rows, seconds):
    # remember the SQL of this request for the box "Behind this page"
    lines = [line.strip() for line in sql.strip().splitlines()]
    g.setdefault("queries", []).append({"sql": "\n".join(lines), "params": list(params), "rows": rows,
                                        "ms": round(seconds * 1000, 1)})


@app.context_processor
def trace_for_templates():
    # every template gets the list of SQL statements
    return {"show_trace": SHOW_TRACE, "sql_queries": lambda: g.get("queries", [])}


# ---------- queries ----------

def statistics():
    # number of entries per table, for the home page
    return query("""
        SELECT (SELECT COUNT(*) FROM patients)                                       AS patients,
               (SELECT COUNT(*) FROM lab_orders)                                     AS orders,
               (SELECT COUNT(*) FROM samples)                                        AS samples,
               (SELECT COUNT(*) FROM results WHERE validation_status = 'Validated')  AS validated_results,
               (SELECT COUNT(*) FROM analyses)                                       AS analyses,
               (SELECT COUNT(*) FROM diagnoses)                                      AS diagnoses,
               (SELECT COUNT(*) FROM loinc_codes)                                    AS loinc_codes,
               (SELECT COUNT(*) FROM uniprot_proteins)                               AS proteins,
               (SELECT COUNT(*) FROM chebi_compounds)                                AS compounds,
               (SELECT MIN(order_time) FROM lab_orders)                              AS first_order,
               (SELECT MAX(order_time) FROM lab_orders)                              AS last_order
    """)[0]


def all_patients():
    # patients with the number of orders and results
    return query("""
        SELECT p.patient_id, p.first_name, p.last_name, p.sex, p.date_of_birth,
               TIMESTAMPDIFF(YEAR, p.date_of_birth, CURDATE())            AS age,
               COUNT(DISTINCT o.order_id)                                 AS orders,
               COUNT(r.result_id)                                         AS results,
               COALESCE(SUM(r.result_id IS NOT NULL AND m.instrument_flag IN ('H', 'L')), 0) AS outside
        FROM patients p
        LEFT JOIN lab_orders o   ON o.patient_id     = p.patient_id
        LEFT JOIN order_items oi ON oi.order_id      = o.order_id
        LEFT JOIN measurements m ON m.order_item_id  = oi.order_item_id
        LEFT JOIN results r      ON r.measurement_id = m.measurement_id AND r.validation_status = 'Validated'
        GROUP BY p.patient_id
        ORDER BY p.last_name, p.first_name
    """)


def all_diagnoses():
    # diagnoses with the number of patients, orders and results
    return query("""
        SELECT dg.icd10_code, dg.diagnosis_name, dg.chapter,
               COUNT(DISTINCT o.patient_id)                               AS patients,
               COUNT(DISTINCT o.order_id)                                 AS orders,
               COUNT(r.result_id)                                         AS results,
               COALESCE(SUM(r.result_id IS NOT NULL AND m.instrument_flag IN ('H', 'L')), 0) AS outside
        FROM diagnoses dg
        LEFT JOIN order_diagnoses od ON od.icd10_code   = dg.icd10_code
        LEFT JOIN lab_orders o       ON o.order_id      = od.order_id
        LEFT JOIN order_items oi     ON oi.order_id     = o.order_id
        LEFT JOIN measurements m     ON m.order_item_id = oi.order_item_id
        LEFT JOIN results r          ON r.measurement_id = m.measurement_id AND r.validation_status = 'Validated'
        GROUP BY dg.icd10_code
        ORDER BY dg.icd10_code
    """)


# ---------- pages ----------

@app.route("/")
def home():
    return render_template("home.html", stats=statistics(), patients=all_patients(),
                           diagnoses=all_diagnoses())


# date formats for the templates, used like {{ order.order_time|day }}
@app.template_filter("day")
def format_day(value):
    # 05.10.2026
    return f"{value:%d.%m.%Y}" if value else ""


# ---------- errors ----------

@app.errorhandler(404)
@app.errorhandler(500)
def show_error(error):
    return render_template("error.html", code=error.code, message=error.description), error.code


@app.errorhandler(mysql.connector.Error)
def database_error(error):
    message = f"The database does not answer ({error.msg}). Is MySQL running, and was 'python3 app.py --setup' run?"
    return render_template("error.html", code=500, message=message), 500


if __name__ == "__main__":
    if "--dump" in sys.argv:
        dump()
        sys.exit()
    if "--setup" in sys.argv:
        setup()
        sys.exit()
    app.run(host="127.0.0.1", port=PORT, debug=False)
