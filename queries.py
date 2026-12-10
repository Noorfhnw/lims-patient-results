# SQL queries of the LIMS website and the numbers for the charts.
# app.py (pages) and api.py (JSON) both use these functions.

import json
import math
import time
from datetime import datetime, timedelta
from decimal import Decimal

import pymysql
from flask import abort, g, request, url_for
from flaskext.mysql import MySQL

# Flask-MySQL opens one connection per request. app.py connects it to the app with mysql.init_app(app)
mysql = MySQL(cursorclass=pymysql.cursors.DictCursor)  # DictCursor gives every row as a dictionary


def query(sql, params=()):
    # runs a SELECT and returns the rows as a list of dictionaries.
    # What the user typed goes into params (%s) and not into the sql text, because of SQL injection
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
            row["url"] = url_for("pages.patient", patient_id=row["id"])
        elif row["type"] == "Doctor":
            row["url"] = url_for("pages.search", doctor=row["id"])
        elif row["type"] == "Technician":
            row["url"] = url_for("pages.search", technician=row["id"])
        elif row["type"] in ("Analysis", "LOINC number"):
            row["url"] = url_for("pages.analysis", code=row["id"])
        elif row["type"] == "Diagnosis":
            row["url"] = url_for("pages.diagnosis", code=row["id"])
        else:  # department
            row["url"] = url_for("pages.search", department=row["id"])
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


def doctor_name(doctor_id):
    rows = query("SELECT CONCAT(first_name, ' ', last_name) AS name FROM doctors WHERE doctor_id = %s", (doctor_id,))
    return rows[0]["name"] if rows else None


def technician_name(technician_id):
    rows = query("SELECT CONCAT(first_name, ' ', last_name) AS name FROM technicians WHERE technician_id = %s",
                 (technician_id,))
    return rows[0]["name"] if rows else None


def find_account(username):
    # the login account with this name, None if there is none
    rows = query("SELECT username, full_name, role, password_hash FROM app_users WHERE username = %s", (username,))
    return rows[0] if rows else None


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


def patient_values(patient_id, code):
    # all results of one analysis of one patient, oldest first (the curve on the patient page)
    return report_rows(RESULTS + " AND p.patient_id = %s AND a.analysis_code = %s"
                                 " ORDER BY m.measurement_time, r.result_id", (patient_id, code))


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


def count_flag(table, key, fields, flag):
    # one more result in the group "key" of the table. fields = the other columns of a new group
    if key not in table:
        table[key] = dict(fields, N=0, H=0, L=0)
    if flag in ("N", "H", "L"):
        table[key][flag] += 1


def largest_first(table):
    return sorted(table.values(), key=lambda entry: entry["N"] + entry["H"] + entry["L"], reverse=True)


def per_analysis(rows):
    # the same per analysis
    table = {}
    for row in rows:
        count_flag(table, row["analysis_code"], {"code": row["analysis_code"], "name": row["analysis_name"]},
                   row["flag"])
    return largest_first(table)


def per_diagnosis(rows):
    # the same per diagnosis
    table = {}
    for row in rows:
        for diagnosis in row["diagnoses"]:
            count_flag(table, diagnosis["icd10_code"],
                       {"code": diagnosis["icd10_code"], "name": diagnosis["diagnosis"]}, row["flag"])
    return largest_first(table)


def per_week(rows):
    # the same per week, the week is named by its Monday
    table = {}
    for row in rows:
        if row["measurement_time"] is None:
            continue
        day = row["measurement_time"].date()
        monday = day - timedelta(days=day.weekday())
        count_flag(table, monday, {"week": monday}, row["flag"])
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


def all_analyses():
    # all analyses with their unit, for the analysis catalogue of the home page
    return query("""
        SELECT a.analysis_code AS code, a.analysis_name AS name, a.sample_type, u.symbol AS unit
        FROM analyses a
        LEFT JOIN units u USING (unit_id)
        ORDER BY a.analysis_name
    """)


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
