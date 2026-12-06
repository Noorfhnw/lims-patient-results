#!/usr/bin/env python3
# Final assignment: Flask website for my LIMS database
#
# python3 app.py --setup    run this once, it creates the read-only MySQL user for the website
# python3 app.py            starts the website, then open http://127.0.0.1:5002
# python3 app.py --dump     writes the database dump lims_dump.sql

import configparser
import functools
import getpass
import json
import math
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pymysql
from flask import Flask, abort, g, jsonify, redirect, render_template, request, session, url_for
from flaskext.mysql import MySQL
from werkzeug.security import check_password_hash

FOLDER = Path(__file__).resolve().parent
CREDENTIALS = FOLDER / "web_user.cnf"  # password of the web user, this file is not in git
DUMP_FILE = FOLDER / "lims_dump.sql"
DATABASE = "Laboratory_Information_Management_System"
WEB_ROLE = "report_reader"
WEB_USER = "report_user"
PORT = 5002  # 5000 is already used on my Mac
PAGE_SIZE = 25  # hits per page
SHOW_TRACE = True  # show the box "Behind this page" (only the admin sees it)

# for the contact page
AUTHOR = "Noor Vinnai"
CONTACT_EMAIL = "noor.vinnai@students.fhnw.ch"
GITHUB_URL = "https://github.com/Noorfhnw/lims-patient-results"

app = Flask(__name__)


# ---------- setup: python3 app.py --setup ----------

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
    file = os.open(CREDENTIALS, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(file, "w", encoding="utf-8") as f:
        f.write("# Login of the web user - keep private, do not hand in.\n"
                f"[client]\nhost = localhost\nport = 3306\nuser = {WEB_USER}\npassword = {password}\n"
                "# Key that signs the cookie of the login.\n"
                f"[flask]\nsecret_key = {secrets.token_hex(32)}\n")
    print(f"SETUP done: role {WEB_ROLE} (read only), user {WEB_USER}@localhost")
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


# ---------- database connection ----------

def read_secret_key():
    # the key that signs the session cookie, from web_user.cnf
    config = configparser.ConfigParser(interpolation=None)
    config.read(CREDENTIALS, encoding="utf-8")
    return config.get("flask", "secret_key", fallback=None) or secrets.token_hex(32)


def read_login():
    # read user and password from web_user.cnf
    config = configparser.ConfigParser(interpolation=None)
    config.read(CREDENTIALS, encoding="utf-8")
    return config["client"] if config.has_section("client") else {}


# Flask-MySQL opens one connection per request
web_login = read_login()
app.config["MYSQL_DATABASE_HOST"] = web_login.get("host", "localhost")
app.config["MYSQL_DATABASE_PORT"] = int(web_login.get("port", 3306))
app.config["MYSQL_DATABASE_USER"] = web_login.get("user")
app.config["MYSQL_DATABASE_PASSWORD"] = web_login.get("password")
app.config["MYSQL_DATABASE_DB"] = DATABASE
app.config["MYSQL_DATABASE_CHARSET"] = "utf8mb4"
mysql = MySQL(app, cursorclass=pymysql.cursors.DictCursor)  # DictCursor gives every row as a dictionary
app.secret_key = read_secret_key()  # needed for the session cookie of the login


def query(sql, params=()):
    # runs a SELECT and returns the rows as a list of dictionaries.
    # What the user typed goes into params (%s) and not into the sql text, because of SQL injection
    if not CREDENTIALS.exists():
        abort(500, f"{CREDENTIALS.name} not found. Run once: python3 app.py --setup")
    cur = mysql.get_db().cursor()
    start = time.perf_counter()
    cur.execute(sql, params or None)
    rows = list(cur.fetchall())
    cur.close()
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
    # every template gets the user and the list of SQL statements
    user = current_user()
    return {"user": user, "show_trace": SHOW_TRACE and user is not None and user["role"] == "admin",
            "sql_queries": lambda: g.get("queries", [])}


@app.after_request
def add_sql_headers(response):
    # tell the browser how many queries the page needed (only for the admin)
    user = current_user()
    if user is None or user["role"] != "admin":
        return response
    queries = g.get("queries", [])
    response.headers["X-SQL-Queries"] = str(len(queries))
    response.headers["X-SQL-Milliseconds"] = str(round(sum(q["ms"] for q in queries), 1))
    return response


# ---------- queries ----------

# the diagnoses of an order as a JSON list (an order can have more than one)
ORDER_DIAGNOSES = """
    (SELECT JSON_ARRAYAGG(JSON_OBJECT('icd10_code', od.icd10_code, 'diagnosis', dg.diagnosis_name))
     FROM order_diagnoses od JOIN diagnoses dg ON dg.icd10_code = od.icd10_code
     WHERE od.order_id = o.order_id) AS diagnoses"""


def report_rows(sql, params=()):
    rows = query(sql, params)
    for row in rows:
        diagnoses = sorted(json.loads(row["diagnoses"] or "[]"), key=lambda d: d["icd10_code"])
        row["diagnoses"] = diagnoses
        # the first diagnosis also as single fields
        row["icd10_code"] = diagnoses[0]["icd10_code"] if diagnoses else None
        row["diagnosis"] = diagnoses[0]["diagnosis"] if diagnoses else None
    return rows


# all validated results with patient, analysis, doctor and technician.
# Every result page uses this query and adds its own WHERE at the end
RESULTS = f"""
    SELECT r.result_id, r.final_value, r.comment, r.validation_time,
           m.instrument_flag AS flag, m.measurement_time,
           a.analysis_code, a.analysis_name, u.symbol AS unit, a.sample_type,
           (SELECT MIN(l.loinc_num) FROM loinc_codes l
            WHERE l.analysis_id = a.analysis_id AND l.is_preferred = TRUE) AS loinc_num,
           p.patient_id, CONCAT(p.first_name, ' ', p.last_name) AS patient, p.sex,
           TIMESTAMPDIFF(YEAR, p.date_of_birth, CURDATE()) AS age,
           o.order_id, o.priority,
           d.doctor_id, CONCAT(d.first_name, ' ', d.last_name) AS doctor, d.department,
           t.technician_id, CONCAT(t.first_name, ' ', t.last_name) AS technician,
           {ORDER_DIAGNOSES},
           i.laboratory_section AS section
    FROM results r
    JOIN technicians t  ON t.technician_id  = r.technician_id
    JOIN measurements m ON m.measurement_id = r.measurement_id
    JOIN instruments i  ON i.instrument_id  = m.instrument_id
    JOIN order_items oi ON oi.order_item_id = m.order_item_id
    JOIN analyses a     ON a.analysis_id    = oi.analysis_id
    LEFT JOIN units u   ON u.unit_id        = a.unit_id
    JOIN lab_orders o   ON o.order_id       = oi.order_id
    JOIN patients p     ON p.patient_id     = o.patient_id
    LEFT JOIN doctors d ON d.doctor_id      = o.doctor_id
    WHERE r.validation_status = 'Validated'
"""


# search fields.  key in the address (?field=doctor): (name on the page, SQL condition)
SEARCH_FIELDS = {
    "patient":    ("Patient",      "CONCAT(p.first_name, ' ', p.last_name) LIKE %s"),
    "doctor":     ("Doctor",       "CONCAT(d.first_name, ' ', d.last_name) LIKE %s"),
    "technician": ("Technician",   "CONCAT(t.first_name, ' ', t.last_name) LIKE %s"),
    "analysis":   ("Analysis",     "a.analysis_name LIKE %s OR a.analysis_code LIKE %s"),
    "diagnosis":  ("Diagnosis",    """EXISTS (SELECT 1 FROM order_diagnoses od JOIN diagnoses dg
                                 ON dg.icd10_code = od.icd10_code WHERE od.order_id = o.order_id
                                 AND (dg.diagnosis_name LIKE %s OR dg.icd10_code LIKE %s))"""),
    "department": ("Department",   "d.department LIKE %s"),
    "loinc":      ("LOINC number", "a.analysis_id IN (SELECT analysis_id FROM loinc_codes WHERE loinc_num LIKE %s)"),
}
# the search form needs the names of the fields
app.jinja_env.globals["search_fields"] = {key: name for key, (name, condition) in SEARCH_FIELDS.items()}


def like_text(term):
    # % and _ typed by the user should be normal characters in LIKE
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# suggestions for the search field: everything whose name starts with the term, with its type
MATCHES = """
    (SELECT 'Patient' AS type, CONCAT(first_name, ' ', last_name) AS text, patient_id AS id
     FROM patients
     WHERE CONCAT(' ', first_name, ' ', last_name) LIKE %s OR patient_id = %s
     ORDER BY last_name, first_name LIMIT 5)
    UNION ALL
    (SELECT 'Doctor', CONCAT_WS(', ', CONCAT(first_name, ' ', last_name), department), doctor_id
     FROM doctors
     WHERE CONCAT(' ', first_name, ' ', last_name) LIKE %s
     ORDER BY last_name, first_name LIMIT 5)
    UNION ALL
    (SELECT 'Technician', CONCAT(first_name, ' ', last_name), technician_id
     FROM technicians
     WHERE CONCAT(' ', first_name, ' ', last_name) LIKE %s
     ORDER BY last_name, first_name LIMIT 5)
    UNION ALL
    (SELECT 'Analysis', CONCAT(analysis_name, ' (', analysis_code, ')'), analysis_code
     FROM analyses
     WHERE CONCAT(' ', analysis_name) LIKE %s OR analysis_code LIKE %s
     ORDER BY analysis_name LIMIT 5)
    UNION ALL
    (SELECT 'Diagnosis', CONCAT(icd10_code, ' ', diagnosis_name), icd10_code
     FROM diagnoses
     WHERE CONCAT(' ', diagnosis_name) LIKE %s OR icd10_code LIKE %s
     ORDER BY icd10_code LIMIT 5)
    UNION ALL
    (SELECT DISTINCT 'Department', department, department
     FROM doctors
     WHERE CONCAT(' ', department) LIKE %s
     ORDER BY department LIMIT 5)
    UNION ALL
    (SELECT 'LOINC number', CONCAT(l.loinc_num, ' ', l.long_common_name), a.analysis_code
     FROM loinc_codes l
     JOIN analyses a ON a.analysis_id = l.analysis_id
     WHERE l.loinc_num LIKE %s
     ORDER BY l.loinc_num LIMIT 5)
"""


def find_matches(term, field=None):
    # suggestions for a term, only of one type if a field is chosen
    if not term:
        return []
    starts = "% " + like_text(term) + "%"  # a word of the name starts with the term
    prefix = like_text(term) + "%"  # a code starts with the term
    number = patient_number(term)
    rows = query(MATCHES, [starts, number, starts, starts, starts, prefix, starts, prefix, starts, prefix])
    if field in SEARCH_FIELDS:
        rows = [row for row in rows if row["type"] == SEARCH_FIELDS[field][0]]
    return with_addresses(rows)


def with_addresses(rows):
    # add the link of the page to every entry
    for row in rows:
        if row["type"] == "Patient":
            row["url"] = url_for("patient", patient_id=row["id"])
        elif row["type"] == "Doctor":
            row["url"] = url_for("search", doctor=row["id"])
        elif row["type"] == "Technician":
            row["url"] = url_for("search", technician=row["id"])
        elif row["type"] in ("Analysis", "LOINC number"):
            row["url"] = url_for("analysis", code=row["id"])
        elif row["type"] == "Diagnosis":
            row["url"] = url_for("diagnosis", code=row["id"])
        else:  # department
            row["url"] = url_for("search", department=row["id"])
    return rows


# all entries of one search field, for the dropdown list (same columns as MATCHES)
OPTIONS = {
    "patient":    """SELECT 'Patient' AS type, CONCAT(first_name, ' ', last_name) AS text, patient_id AS id
                     FROM patients ORDER BY last_name, first_name""",
    "doctor":     """SELECT 'Doctor' AS type, CONCAT_WS(', ', CONCAT(first_name, ' ', last_name), department) AS text,
                            doctor_id AS id
                     FROM doctors ORDER BY last_name, first_name""",
    "technician": """SELECT 'Technician' AS type, CONCAT(first_name, ' ', last_name) AS text, technician_id AS id
                     FROM technicians ORDER BY last_name, first_name""",
    "analysis":   """SELECT 'Analysis' AS type, CONCAT(analysis_name, ' (', analysis_code, ')') AS text,
                            analysis_code AS id
                     FROM analyses ORDER BY analysis_name""",
    "diagnosis":  """SELECT 'Diagnosis' AS type, CONCAT(icd10_code, ' ', diagnosis_name) AS text, icd10_code AS id
                     FROM diagnoses ORDER BY icd10_code""",
    "department": """SELECT DISTINCT 'Department' AS type, department AS text, department AS id
                     FROM doctors WHERE department IS NOT NULL ORDER BY department""",
    "loinc":      """SELECT 'LOINC number' AS type, CONCAT(l.loinc_num, ' ', l.long_common_name) AS text,
                            a.analysis_code AS id
                     FROM loinc_codes l JOIN analyses a ON a.analysis_id = l.analysis_id ORDER BY l.loinc_num""",
}


def all_options(field):
    return with_addresses(query(OPTIONS[field]))


def patient_number(term):
    # the term as a patient ID if it is a number, else None
    if term.isdecimal():
        digits = term.lstrip("0")
        if len(digits) <= 10:
            return int(digits or "0")
    return None


def find_results(term="", filters=None):
    # the search: validated results that match the term and the filters
    # filters is a dictionary like {"field": "analysis", "flag": "abnormal", "start": "2026-09-01", "doctor": 3}
    filters = filters or {}
    sql = RESULTS
    params = []
    field = filters.get("field")  # None = search in all fields
    if term.isdecimal() and field in (None, "patient"):
        sql += " AND p.patient_id = %s"
        params.append(patient_number(term))
    elif term:
        like = "%" + like_text(term) + "%"
        if field:
            condition = SEARCH_FIELDS[field][1]
        else:  # all fields, joined with OR
            condition = " OR ".join(sql_condition for name, sql_condition in SEARCH_FIELDS.values())
        sql += " AND (" + condition + ")"
        params += [like] * condition.count("%s")
    if "diagnosis" in filters:
        sql += " AND EXISTS (SELECT 1 FROM order_diagnoses od WHERE od.order_id = o.order_id AND od.icd10_code = %s)"
        params.append(filters["diagnosis"])
    if "department" in filters:
        sql += " AND d.department = %s"
        params.append(filters["department"])
    if filters.get("flag") == "abnormal":
        sql += " AND m.instrument_flag IN ('H', 'L')"
    if "start" in filters:
        sql += " AND m.measurement_time >= %s"
        params.append(filters["start"])
    if "end" in filters:  # the whole end day counts
        sql += " AND m.measurement_time < DATE_ADD(%s, INTERVAL 1 DAY)"
        params.append(filters["end"])
    if "doctor" in filters:
        sql += " AND d.doctor_id = %s"
        params.append(filters["doctor"])
    if "technician" in filters:
        sql += " AND t.technician_id = %s"
        params.append(filters["technician"])
    return report_rows(sql + " ORDER BY m.measurement_time DESC, r.result_id DESC", params)


def all_doctors():
    # doctors with the number of patients, orders, tests and results
    return query("""
        SELECT d.doctor_id, CONCAT(d.first_name, ' ', d.last_name) AS name, d.department,
               COUNT(DISTINCT o.patient_id)     AS patients,
               COUNT(DISTINCT o.order_id)       AS orders,
               COUNT(DISTINCT oi.order_item_id) AS tests,
               COUNT(DISTINCT CASE WHEN r.validation_status = 'Validated' THEN r.result_id END) AS results
        FROM doctors d
        LEFT JOIN lab_orders o   ON o.doctor_id      = d.doctor_id
        LEFT JOIN order_items oi ON oi.order_id      = o.order_id
        LEFT JOIN measurements m ON m.order_item_id  = oi.order_item_id
        LEFT JOIN results r      ON r.measurement_id = m.measurement_id
        GROUP BY d.doctor_id
        ORDER BY tests DESC, name
    """)


def all_technicians():
    # technicians with the number of validated and rejected results and the mean time to validate
    return query("""
        SELECT t.technician_id, CONCAT(t.first_name, ' ', t.last_name) AS name,
               COALESCE(SUM(r.validation_status = 'Validated'), 0) AS validated,
               COALESCE(SUM(r.validation_status = 'Rejected'), 0)  AS rejected,
               ROUND(AVG(CASE WHEN r.validation_status = 'Validated'
                         THEN TIMESTAMPDIFF(SECOND, m.measurement_time, r.validation_time) END) / 60) AS minutes,
               MAX(CASE WHEN r.validation_status = 'Validated' THEN r.validation_time END) AS last_validation
        FROM technicians t
        LEFT JOIN results r      ON r.technician_id  = t.technician_id
        LEFT JOIN measurements m ON m.measurement_id = r.measurement_id
        GROUP BY t.technician_id
        ORDER BY validated DESC, name
    """)


def all_units():
    # units of the analyses with their UCUM code
    return query("""
        SELECT u.symbol, u.unit_name, u.ucum_code, u.quantity,
               GROUP_CONCAT(a.analysis_code ORDER BY a.analysis_code SEPARATOR ', ') AS analyses
        FROM units u
        LEFT JOIN analyses a ON a.unit_id = u.unit_id
        GROUP BY u.unit_id
        ORDER BY u.quantity, u.symbol
    """)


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


def all_departments():
    # departments for the selection above the charts
    rows = query("SELECT DISTINCT department FROM doctors WHERE department IS NOT NULL ORDER BY department")
    return [row["department"] for row in rows]


CHECK_UP = "Z00"  # check-up: here normal values are the expected ones


def lab_supports(code, results, outside):
    # does the lab support the diagnosis? yes if at least one result is outside the range.
    # For the check-up it is the other way round. None = the patient has no result
    if not results:
        return None
    if code == CHECK_UP:
        return outside == 0
    return outside > 0


def diagnosis_support():
    # per diagnosis: how many patients are supported by the lab and how many not
    rows = query("""
        SELECT od.icd10_code, o.patient_id, COUNT(r.result_id) AS results,
               COALESCE(SUM(m.instrument_flag IN ('H', 'L')), 0) AS outside
        FROM order_diagnoses od
        JOIN lab_orders o   ON o.order_id       = od.order_id
        JOIN order_items oi ON oi.order_id      = o.order_id
        JOIN measurements m ON m.order_item_id  = oi.order_item_id
        JOIN results r      ON r.measurement_id = m.measurement_id AND r.validation_status = 'Validated'
        GROUP BY od.icd10_code, o.patient_id""")
    support = {}
    for row in rows:  # one row per patient and diagnosis
        counts = support.setdefault(row["icd10_code"], {"supported": 0, "not_supported": 0})
        if lab_supports(row["icd10_code"], row["results"], row["outside"]):
            counts["supported"] += 1
        else:
            counts["not_supported"] += 1
    return support


def all_diagnoses():
    # diagnoses with the number of patients, orders and results, and the support numbers
    diagnoses = query("""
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
    support = diagnosis_support()
    for diagnosis in diagnoses:
        diagnosis.update(support.get(diagnosis["icd10_code"], {"supported": 0, "not_supported": 0}))
    return diagnoses


def load_diagnosis(code):
    # one diagnosis with its results and patients (404 if the code does not exist)
    rows = query("SELECT icd10_code, diagnosis_name, chapter FROM diagnoses WHERE icd10_code = %s", (code,))
    if not rows:
        abort(404, f"There is no diagnosis with the ICD-10 code {code}.")
    diagnosis = rows[0]
    diagnosis["results"] = find_results(filters={"diagnosis": code})
    diagnosis["results"].reverse()  # oldest first
    diagnosis["patients"] = query("""
        SELECT p.patient_id, p.first_name, p.last_name, p.sex,
               TIMESTAMPDIFF(YEAR, p.date_of_birth, CURDATE()) AS age,
               COUNT(DISTINCT o.order_id) AS orders, MIN(o.order_time) AS first_order, MAX(o.order_time) AS last_order,
               COUNT(r.result_id) AS results,
               COALESCE(SUM(r.result_id IS NOT NULL AND m.instrument_flag IN ('H', 'L')), 0) AS outside
        FROM order_diagnoses od
        JOIN lab_orders o ON o.order_id   = od.order_id
        JOIN patients p   ON p.patient_id = o.patient_id
        LEFT JOIN order_items oi ON oi.order_id      = o.order_id
        LEFT JOIN measurements m ON m.order_item_id  = oi.order_item_id
        LEFT JOIN results r      ON r.measurement_id = m.measurement_id AND r.validation_status = 'Validated'
        WHERE od.icd10_code = %s
        GROUP BY p.patient_id
        ORDER BY p.last_name, p.first_name""", (code,))
    # True, False or None for every patient
    for person in diagnosis["patients"]:
        person["supported"] = lab_supports(code, person["results"], person["outside"])
    answers = [person["supported"] for person in diagnosis["patients"]]
    diagnosis["support"] = {"supported": answers.count(True), "not_supported": answers.count(False)}
    return diagnosis


def load_patient(patient_id):
    # one patient with orders and results (404 if the ID does not exist)
    rows = query("""SELECT patient_id, first_name, last_name, sex, date_of_birth,
                           TIMESTAMPDIFF(YEAR, date_of_birth, CURDATE()) AS age
                    FROM patients WHERE patient_id = %s""", (patient_id,))
    if not rows:
        abort(404, f"There is no patient with the ID {patient_id}.")
    patient = rows[0]
    patient["orders"] = report_rows(f"""
        SELECT o.order_id, o.order_time, o.priority, o.status, d.department,
               d.doctor_id, CONCAT(d.first_name, ' ', d.last_name) AS doctor,
               {ORDER_DIAGNOSES},
               (SELECT COUNT(*) FROM order_items oi WHERE oi.order_id = o.order_id) AS items
        FROM lab_orders o
        LEFT JOIN doctors d          ON d.doctor_id   = o.doctor_id
        WHERE o.patient_id = %s
        ORDER BY o.order_time DESC, o.order_id DESC""", (patient_id,))
    # the diagnoses of the patient, every diagnosis once
    patient["diagnoses"] = []
    for order in patient["orders"]:
        for entry in order["diagnoses"]:
            if entry not in patient["diagnoses"]:
                patient["diagnoses"].append(entry)
    patient["results"] = report_rows(RESULTS + " AND p.patient_id = %s ORDER BY m.measurement_time, r.result_id",
                                     (patient_id,))
    return patient


def load_analysis(code):
    # one analysis with LOINC codes, proteins, compounds and results (404 if the code does not exist)
    rows = query("""SELECT a.analysis_id, a.analysis_code, a.analysis_name, a.sample_type,
                           u.symbol AS unit, u.unit_name, u.ucum_code, u.quantity
                    FROM analyses a
                    LEFT JOIN units u ON u.unit_id = a.unit_id
                    WHERE a.analysis_code = %s""", (code,))
    if not rows:
        abort(404, f"There is no analysis with the code {code}.")
    analysis = rows[0]
    analysis_id = analysis.pop("analysis_id")
    analysis["loinc_codes"] = query(
        "SELECT loinc_num, long_common_name, method, loinc_unit, is_preferred "
        "FROM loinc_codes WHERE analysis_id = %s ORDER BY is_preferred DESC, loinc_num", (analysis_id,))
    analysis["proteins"] = query(
        "SELECT p.uniprot_acc, p.gene_name, p.protein_name, p.sequence_length, p.mass_da, p.function_text "
        "FROM analysis_proteins ap JOIN uniprot_proteins p ON p.uniprot_acc = ap.uniprot_acc "
        "WHERE ap.analysis_id = %s ORDER BY p.gene_name", (analysis_id,))
    analysis["compounds"] = query(
        "SELECT c.chebi_id, c.name, c.formula, c.molar_mass, c.charge, c.definition "
        "FROM analysis_compounds ac JOIN chebi_compounds c ON c.chebi_id = ac.chebi_id "
        "WHERE ac.analysis_id = %s", (analysis_id,))
    analysis["results"] = report_rows(RESULTS + " AND a.analysis_code = %s ORDER BY m.measurement_time, r.result_id",
                                      (code,))
    return analysis


# ---------- numbers for the charts ----------

def flag_counts(rows):
    # how many results are normal (N), high (H) and low (L)
    counts = {"N": 0, "H": 0, "L": 0}
    for row in rows:
        if row["flag"] in counts:
            counts[row["flag"]] += 1
    return counts


def per_analysis(rows):
    # the same per analysis
    table = {}
    for row in rows:
        code = row["analysis_code"]
        if code not in table:
            table[code] = {"code": code, "name": row["analysis_name"], "N": 0, "H": 0, "L": 0}
        if row["flag"] in ("N", "H", "L"):
            table[code][row["flag"]] += 1
    return sorted(table.values(), key=lambda entry: entry["N"] + entry["H"] + entry["L"], reverse=True)


def per_diagnosis(rows):
    # the same per diagnosis
    table = {}
    for row in rows:
        for diagnosis in row["diagnoses"]:
            code = diagnosis["icd10_code"]
            if code not in table:
                table[code] = {"code": code, "name": diagnosis["diagnosis"], "N": 0, "H": 0, "L": 0}
            if row["flag"] in ("N", "H", "L"):
                table[code][row["flag"]] += 1
    return sorted(table.values(), key=lambda entry: entry["N"] + entry["H"] + entry["L"], reverse=True)


def per_week(rows):
    # the same per week, the week is named by its Monday
    table = {}
    for row in rows:
        if row["measurement_time"] is None:
            continue
        day = row["measurement_time"].date()
        monday = day - timedelta(days=day.weekday())
        if monday not in table:
            table[monday] = {"week": monday, "N": 0, "H": 0, "L": 0}
        if row["flag"] in ("N", "H", "L"):
            table[monday][row["flag"]] += 1
    weeks = []
    if table:
        monday = min(table)
        while monday <= max(table):
            weeks.append(table.get(monday, {"week": monday, "N": 0, "H": 0, "L": 0}))
            monday += timedelta(days=7)
    return weeks


AGE_GROUPS = [(0, 19, "0-19"), (20, 39, "20-39"), (40, 59, "40-59"), (60, 79, "60-79"), (80, 150, "80+")]


def per_age_group(rows):
    # patients per age group, women and men
    patients = {row["patient_id"]: row for row in rows}  # every patient once
    groups = [{"group": name, "female": 0, "male": 0, "unknown": 0} for first, last, name in AGE_GROUPS]
    for row in patients.values():
        for position, (first, last, name) in enumerate(AGE_GROUPS):
            if row["age"] is not None and first <= row["age"] <= last:
                groups[position][row["sex"] if row["sex"] in ("female", "male") else "unknown"] += 1
    return groups


def chart_numbers(rows):
    # all numbers for the charts of a result page
    return {"summary": summary(rows), "flags": flag_counts(rows), "analyses": per_analysis(rows),
            "diagnoses": per_diagnosis(rows), "weeks": per_week(rows), "ages": per_age_group(rows)}


def summary(rows):
    # numbers for the sentence above the result table
    flags = flag_counts(rows)
    outside = flags["H"] + flags["L"]
    return {"results": len(rows),
            "patients": len({row["patient_id"] for row in rows}),
            "analyses": len({row["analysis_code"] for row in rows}),
            "outside": outside,
            "outside_percent": round(100 * outside / len(rows)) if rows else 0}


def to_number(text):
    # '6.9' -> 6.9
    try:
        value = float(text)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def chart_values(rows):
    # points for the curve, one per result
    return [{"time": row["measurement_time"], "patient": row["patient"], "patient_id": row["patient_id"],
             "value": row["final_value"], "number": to_number(row["final_value"]), "flag": row["flag"],
             "comment": row["comment"], "technician": row["technician"]}
            for row in rows]


def cumulative_report(patient):
    # the results of one patient as a table like in KISIM: one line per analysis, one column per lab order
    lines = {}
    for result in patient["results"]:
        code = result["analysis_code"]
        if code not in lines:
            lines[code] = {"code": code, "name": result["analysis_name"], "unit": result["unit"],
                           "section": result["section"] or "Other", "outside": False, "count": 0, "cells": {}}
        lines[code]["cells"].setdefault(result["order_id"], []).append(result)
        lines[code]["count"] += 1
        if result["flag"] in ("H", "L"):
            lines[code]["outside"] = True

    orders_with_results = {result["order_id"] for result in patient["results"]}
    columns = [order for order in patient["orders"] if order["order_id"] in orders_with_results]
    columns.reverse()  # oldest order on the left

    sections = {}
    for line in sorted(lines.values(), key=lambda line: (line["section"], line["name"])):
        sections.setdefault(line["section"], []).append(line)
    return columns, sections


# ---------- login and roles ----------
# visitor: only statistics, no names.  staff: names, results and patient pages.
# admin: like staff, and the box "Behind this page". The accounts are in the table app_users

def find_user(username, password):
    # the account with this name if the password is right, else None
    rows = query("SELECT username, full_name, role, password_hash FROM app_users WHERE username = %s", (username,))
    if rows and check_password_hash(rows[0]["password_hash"], password):
        return {"username": rows[0]["username"], "name": rows[0]["full_name"], "role": rows[0]["role"]}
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
app.jinja_env.globals["public_fields"] = PUBLIC_FIELDS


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
            if request.path.startswith("/api/"):
                abort(401, "Log in first, or send the name and the password of an account (curl -u name).")
            return redirect(url_for("login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)
    return checked


@app.route("/login", methods=["GET", "POST"])
def login():
    target = request.values.get("next", "")
    if not target.startswith("/") or target.startswith("//"):  # only pages of this website
        target = url_for("home")
    error = None
    if request.method == "POST":
        user = find_user(request.form.get("username", "").strip(), request.form.get("password", ""))
        if user:
            session["user"] = user
            # remember the user name for 30 days so the field is filled next time (never the password)
            response = redirect(target)
            response.set_cookie("last_user", user["username"], max_age=30 * 24 * 3600, httponly=True, samesite="Lax")
            return response
        error = "The user name or the password is not right."
    return render_template("login.html", next=target, error=error)


@app.route("/logout")
def logout():
    session.pop("user", None)
    return redirect(url_for("home"))


# ---------- pages ----------

@app.route("/")
def home():
    view = request.args.get("view", "diagnoses")
    if view not in ("diagnoses", "analyses", "activity"):
        view = "diagnoses"
    return render_template("home.html", stats=statistics(), view=view,
                           diagnoses=all_diagnoses() if view == "diagnoses" else [],
                           departments=all_departments() if view == "activity" else [],
                           analyses=query("""SELECT a.analysis_code AS code, a.analysis_name AS name, a.sample_type,
                                                    u.symbol AS unit FROM analyses a LEFT JOIN units u USING (unit_id)
                                             ORDER BY a.analysis_name""") if view == "analyses" else [])


@app.route("/search")
@app.route("/search/<path:term>")
def search(term=""):
    # result page, examples:  /search/glucose?flag=abnormal   /search?doctor=3   /search/glucose?page=2
    filters = read_filters()
    typed = request.args.get("q", "").strip().strip("/")
    if typed:  # the form sends ?q=..., forward to /search/<term>
        return redirect(url_for("search", term=typed, **filters))

    # a visitor can search the statistics, but not for a person
    if not names_allowed() and not search_is_public(term, filters):
        return redirect(url_for("login", next=request.full_path.rstrip("?")))

    # no list without a search
    searched = bool(term or filters.keys() - {"field"})
    rows = find_results(term, filters) if searched else []

    # split the hits into pages of 25
    pages = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = request.args.get("page", 1, type=int)
    page = min(max(page, 1), pages)
    first = (page - 1) * PAGE_SIZE
    return render_template("results.html", term=term, filters=filters, searched=searched,
                           heading=search_heading(term, filters) if searched else "Search",
                           matches=find_matches(term, filters.get("field")),
                           rows=rows[first:first + PAGE_SIZE] if names_allowed() else [], first_row=first + 1,
                           page=page, pages=pages, summary=summary(rows))


def read_filters():
    # filters from the address:  ?field=analysis&flag=abnormal&start=2026-09-01&doctor=3
    filters = {}
    if request.args.get("field") in SEARCH_FIELDS:
        filters["field"] = request.args["field"]
    if request.args.get("flag") == "abnormal":
        filters["flag"] = "abnormal"
    for name in ("department", "diagnosis"):
        if request.args.get(name):
            filters[name] = request.args[name]
    for name in ("start", "end"):
        if not request.args.get(name):
            continue
        try:
            day = datetime.strptime(request.args.get(name, ""), "%Y-%m-%d")
            filters[name] = day.date().isoformat()
        except ValueError:
            abort(400, f"Enter a valid {name} date in YYYY-MM-DD format.")
    if "start" in filters and "end" in filters and filters["start"] > filters["end"]:
        abort(400, "The start date must be on or before the end date.")
    for name in ("doctor", "technician"):
        number = request.args.get(name, type=int)
        if request.args.get(name):
            if number is None or number < 1:
                abort(400, f"Enter a positive integer for the {name} ID.")
            filters[name] = number
    return filters


def search_heading(term, filters):
    # title of the result page, for example: Results for "glucose" (Analysis), ordered by Andrea Kessler
    if term and "field" in filters:  # Results for "Kessler" (Doctor)
        parts = [f'Results for "{term}" ({SEARCH_FIELDS[filters["field"]][0]})']
    elif term:
        parts = [f'Results for "{term}"']
    else:
        parts = ["All validated results"]
    if "diagnosis" in filters:
        parts.append("with diagnosis " + filters["diagnosis"])
    if "department" in filters:
        parts.append("from " + filters["department"])
    if "doctor" in filters:
        rows = query("SELECT CONCAT(first_name, ' ', last_name) AS name FROM doctors WHERE doctor_id = %s",
                     (filters["doctor"],))
        parts.append("ordered by " + (rows[0]["name"] if rows else "an unknown doctor"))
    if "technician" in filters:
        rows = query("SELECT CONCAT(first_name, ' ', last_name) AS name FROM technicians WHERE technician_id = %s",
                     (filters["technician"],))
        parts.append("validated by " + (rows[0]["name"] if rows else "an unknown technician"))
    # "from 01.09.2026 to 30.09.2026"
    period = []
    if "start" in filters:
        period.append("from " + format_day(datetime.strptime(filters["start"], "%Y-%m-%d")))
    if "end" in filters:
        period.append("to " + format_day(datetime.strptime(filters["end"], "%Y-%m-%d")))
    if period:
        parts.append(" ".join(period))
    return ", ".join(parts)


@app.route("/staff")
@login_required
def staff():
    # doctors and technicians
    return render_template("staff.html", doctors=all_doctors(), technicians=all_technicians())


@app.route("/diagnosis/<code>")
def diagnosis(code):
    # one diagnosis. A visitor sees the numbers, the patients are only for users
    entry = load_diagnosis(code)
    patient_count = len(entry["patients"])
    if not names_allowed():
        entry["patients"] = []
    return render_template("diagnosis.html", diagnosis=entry, summary=summary(entry["results"]),
                           patient_count=patient_count)


@app.route("/patient/<int:patient_id>")
@login_required
def patient(patient_id):
    # one patient: the cumulative lab report
    person = load_patient(patient_id)
    by_order = {}
    for result in person["results"]:
        by_order.setdefault(result["order_id"], []).append(result)
    for order in person["orders"]:
        order["results"] = by_order.get(order["order_id"], [])
    columns, sections = cumulative_report(person)
    return render_template("patient.html", patient=person, summary=summary(person["results"]),
                           columns=columns, sections=sections,
                           order_view=request.args.get("view") == "orders" or not person["results"])


@app.route("/analysis/<code>")
def analysis(code):
    # one analysis with the links to LOINC, UniProt and ChEBI
    entry = load_analysis(code)
    numbers = summary(entry["results"])
    patients = sorted({(r["patient"], r["patient_id"]) for r in entry["results"]})
    if not names_allowed():
        entry["results"] = []
        patients = []
    return render_template("analysis.html", analysis=entry, summary=numbers, patients=patients)


@app.route("/help")
def help_page():
    return render_template("help.html", units=all_units())


@app.route("/about")
def about():
    return render_template("about.html", stats=statistics())


@app.route("/contact")
def contact():
    return render_template("contact.html", author=AUTHOR, email=CONTACT_EMAIL, github=GITHUB_URL)


# date formats for the templates, used like {{ order.order_time|day }}
@app.template_filter("day")
def format_day(value):
    # 05.10.2026
    return f"{value:%d.%m.%Y}" if value else ""


@app.template_filter("minute")
def format_minute(value):
    # 05.10.2026 14:30
    return f"{value:%d.%m.%Y %H:%M}" if value else ""


@app.template_filter("clock")
def format_clock(value):
    # 14:30
    return f"{value:%H:%M}" if value else ""


# ---------- REST API (JSON) ----------

def as_json(data):
    # change dates to text like 2026-10-12 14:30, then return JSON
    def plain(value):
        if isinstance(value, dict):
            return {key: plain(v) for key, v in value.items()}
        if isinstance(value, list):
            return [plain(v) for v in value]
        if isinstance(value, datetime):
            return value.isoformat(sep=" ", timespec="minutes")
        if isinstance(value, date):
            return value.isoformat()
        return value
    return jsonify(plain(data))


@app.route("/api/statistics")
def api_statistics():
    return as_json(statistics())


@app.route("/api/search")
@app.route("/api/search/<path:term>")
def api_search(term=""):
    # the search hits with their statistics
    filters = read_filters()
    if not names_allowed() and not search_is_public(term, filters):
        abort(401, "Log in first, or send the name and the password of an account (curl -u name).")
    rows = find_results(term, filters)
    data = {"term": term, "filters": filters}
    data.update(chart_numbers(rows))
    data["results"] = rows if (current_user() and (term or filters.keys() - {"field"})) else []
    return as_json(data)


@app.route("/api/suggest/<path:term>")
def api_suggest(term):
    # suggestions for the search field
    matches = find_matches(term.strip(), request.args.get("field"))
    if not names_allowed():
        public_types = [SEARCH_FIELDS[field][0] for field in PUBLIC_FIELDS]
        matches = [match for match in matches if match["type"] in public_types]
    return as_json(matches)


@app.route("/api/options/<field>")
def api_options(field):
    # all entries of one search field
    if field not in OPTIONS:
        abort(404, f"There is no search field {field}.")
    if not names_allowed() and field not in PUBLIC_FIELDS:
        abort(401, "Log in first, or send the name and the password of an account (curl -u name).")
    return as_json(all_options(field))


@app.route("/api/doctors")
@login_required
def api_doctors():
    return as_json(all_doctors())


@app.route("/api/technicians")
@login_required
def api_technicians():
    return as_json(all_technicians())


@app.route("/api/units")
def api_units():
    return as_json(all_units())


@app.route("/api/diagnoses")
def api_diagnoses():
    return as_json(all_diagnoses())


@app.route("/api/diagnoses/<code>")
def api_diagnosis(code):
    entry = load_diagnosis(code)
    entry.update(chart_numbers(entry["results"]))
    if not names_allowed():  # a visitor gets the numbers of the charts, no persons
        entry["patients"] = []
        entry["results"] = []
    return as_json(entry)


@app.route("/api/patients")
@login_required
def api_patients():
    return as_json(all_patients())


@app.route("/api/patients/<int:patient_id>")
@login_required
def api_patient(patient_id):
    person = load_patient(patient_id)
    person["flags"] = flag_counts(person["results"])
    return as_json(person)


@app.route("/api/patients/<int:patient_id>/analyses/<code>")
@login_required
def api_patient_analysis(patient_id, code):
    # all values of one analysis of one patient, oldest first
    rows = report_rows(RESULTS + " AND p.patient_id = %s AND a.analysis_code = %s ORDER BY m.measurement_time, r.result_id",
                 (patient_id, code))
    if not rows:
        abort(404, f"Patient {patient_id} has no validated result of the analysis {code}.")
    first = rows[0]
    return as_json({"patient_id": patient_id,
                    "analysis": {"code": code, "name": first["analysis_name"], "unit": first["unit"],
                                 "sample_type": first["sample_type"], "loinc_num": first["loinc_num"]},
                    "values": chart_values(rows)})


@app.route("/api/analyses/<code>")
def api_analysis(code):
    entry = load_analysis(code)
    entry["flags"] = flag_counts(entry["results"])
    entry["values"] = chart_values(entry["results"])
    if not names_allowed():  # a visitor gets the values, but not whose they are
        entry["results"] = []
        for value in entry["values"]:
            value["patient"] = value["patient_id"] = value["technician"] = value["comment"] = None
    return as_json(entry)


# ---------- errors ----------

@app.errorhandler(400)
@app.errorhandler(401)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(500)
def show_error(error):
    # errors of the API are returned as JSON, all others as a page
    if request.path.startswith("/api/"):
        return jsonify(error=error.description), error.code
    return render_template("error.html", code=error.code, message=error.description), error.code


@app.errorhandler(pymysql.MySQLError)
def database_error(error):
    message = (f"The database does not answer ({error.args[-1]}). Is MySQL running, and was "
               "'python3 app.py --setup' run before the website was started?")
    if request.path.startswith("/api/"):
        return jsonify(error=message), 500
    return render_template("error.html", code=500, message=message), 500


if __name__ == "__main__":
    if "--dump" in sys.argv:
        dump()
        sys.exit()
    if "--setup" in sys.argv:
        setup()
        sys.exit()
    app.run(host="127.0.0.1", port=PORT, debug=False)
