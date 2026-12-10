#!/usr/bin/env python3
# Adds test data to my LIMS database so that the website has more to show:
# diagnoses, more patients with lab orders, units, more analyses, red blood count, eGFR,
# inpatients and the accounts for the login.
#
# python3 add_data.py       connects as MySQL root, like flask --app app setup
# flask --app app setup     afterwards, so that the web user can read the new tables
# flask --app app dump      writes the new dump
#
# The script can be started again, a step that is already done is skipped.
# All patients are invented. random.seed gives the same data every time.

import configparser
import json
import random
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

from werkzeug.security import generate_password_hash

from app import admin_connection

random.seed(2026)
LAST_DAY = datetime(2026, 11, 27, 18, 0)  # no order after this day
LAST_OLD_ORDER = 42  # the orders 1 - 42 come from the ETL exercise
LOINC_API = "https://clinicaltables.nlm.nih.gov/api/loinc_items/v3/search"  # same API as in week 10

# ---------- reference data ----------

# analysis code: (lower limit, upper limit, decimals, instruments)
# limits from the analysis catalog (Week7_ETL). Iron had none: 10 - 30 µmol/L
ANALYSES = {
    "GLU":   (3.9, 6.1, 1, [1, 2]),   "CREA":  (50, 110, 0, [1, 2]),   "NA":   (135, 145, 0, [1, 2]),
    "K":     (3.5, 5.1, 1, [1, 2]),   "CRP":   (0, 5, 1, [1, 2]),      "ALT":  (0, 45, 0, [1, 2]),
    "TSH":   (0.27, 4.2, 2, [3]),     "TROP":  (0, 14, 0, [3]),        "HGB":  (120, 170, 0, [4, 5]),
    "WBC":   (4.0, 10.0, 1, [4, 5]),  "PLT":   (150, 400, 0, [4, 5]),  "HBA1C": (4.0, 6.0, 1, [1]),
    "INR":   (0.8, 1.2, 2, [6]),      "DDIM":  (0, 0.5, 2, [6]),       "UPROT": (0, 150, 0, [1, 2]),
    "FE":    (10, 30, 1, [1, 2]),
    # the analyses of step 5
    "CHOL":  (3.0, 5.0, 1, [1, 2]),   "LDL":   (1.0, 3.0, 1, [1, 2]),  "HDL":  (1.0, 2.2, 1, [1, 2]),
    "TRIG":  (0.4, 1.7, 1, [1, 2]),   "AST":   (0, 40, 0, [1, 2]),     "GGT":  (0, 60, 0, [1, 2]),
    "BILI":  (3, 21, 0, [1, 2]),      "UREA":  (2.5, 7.8, 1, [1, 2]),  "CA":   (2.15, 2.55, 2, [1, 2]),
    "FERR":  (30, 300, 0, [3]),       "FT4":   (12, 22, 1, [3]),       "BNP":  (0, 125, 0, [3]),
    # the red blood count of step 6
    "ERY":   (4.0, 5.8, 2, [4, 5]),   "HCT":   (36, 50, 1, [4, 5]),    "MCV":  (80, 98, 0, [4, 5]),
    "MCH":   (27, 33, 1, [4, 5]),     "MCHC":  (320, 360, 0, [4, 5]),
    # step 7: eGFR below 60 = reduced kidney function, no upper limit
    "EGFR":  (60, 999, 0, [1, 2]),
}

# one entry per diagnosis
# tests: (from, to) = abnormal value at the first order, None = normal
# course: "better" = values go back to normal, "stable" = values stay abnormal (chronic)
# acute: True = several orders in a few days, False = one order every few weeks
DIAGNOSES = [
    {"code": "A41", "name": "Other sepsis", "chapter": "Certain infectious and parasitic diseases",
     "department": "Emergency Medicine", "age": (55, 90), "patients": 2, "acute": True, "course": "better",
     "tests": {"CRP": (140, 320), "WBC": (14, 26), "PLT": (70, 140), "CREA": (120, 240), "NA": None}},
    {"code": "D50", "name": "Iron deficiency anaemia", "chapter": "Diseases of the blood and blood-forming organs",
     "department": "Hematology", "age": (18, 55), "patients": 3, "acute": False, "course": "better",
     "tests": {"HGB": (78, 112), "FE": (2.5, 8.5), "PLT": None, "WBC": None}},
    {"code": "D69", "name": "Purpura and other haemorrhagic conditions",
     "chapter": "Diseases of the blood and blood-forming organs",
     "department": "Hematology", "age": (30, 80), "patients": 2, "acute": False, "course": "better",
     "tests": {"PLT": (25, 110), "HGB": None, "WBC": None, "INR": None}},
    {"code": "E03", "name": "Other hypothyroidism", "chapter": "Endocrine, nutritional and metabolic diseases",
     "department": "Endocrinology", "age": (30, 80), "patients": 3, "acute": False, "course": "better",
     "tests": {"TSH": (5.5, 18.0), "CREA": None, "HGB": None}},
    {"code": "E05", "name": "Thyrotoxicosis [hyperthyroidism]", "chapter": "Endocrine, nutritional and metabolic diseases",
     "department": "Endocrinology", "age": (25, 65), "patients": 2, "acute": False, "course": "better",
     "tests": {"TSH": (0.01, 0.15), "ALT": None, "HGB": None}},
    {"code": "E11", "name": "Type 2 diabetes mellitus", "chapter": "Endocrine, nutritional and metabolic diseases",
     "department": "Endocrinology", "age": (45, 85), "patients": 5, "acute": False, "course": "better",
     "tests": {"GLU": (7.5, 14.0), "HBA1C": (7.2, 10.8), "CREA": None, "UPROT": None}},
    {"code": "E87", "name": "Other disorders of fluid, electrolyte and acid-base balance",
     "chapter": "Endocrine, nutritional and metabolic diseases",
     "department": "Internal Medicine", "age": (60, 92), "patients": 2, "acute": True, "course": "better",
     "tests": {"NA": (121, 132), "K": (2.7, 3.3), "CREA": None, "GLU": None}},
    {"code": "I21", "name": "Acute myocardial infarction", "chapter": "Diseases of the circulatory system",
     "department": "Cardiology", "age": (50, 88), "patients": 3, "acute": True, "course": "better",
     "tests": {"TROP": (45, 900), "CRP": (6, 30), "GLU": None, "CREA": None, "K": None}},
    {"code": "I26", "name": "Pulmonary embolism", "chapter": "Diseases of the circulatory system",
     "department": "Emergency Medicine", "age": (35, 85), "patients": 2, "acute": True, "course": "better",
     "tests": {"DDIM": (1.2, 6.5), "TROP": (15, 60), "CRP": (8, 60), "INR": None}},
    {"code": "I48", "name": "Atrial fibrillation and flutter", "chapter": "Diseases of the circulatory system",
     "department": "Cardiology", "age": (60, 90), "patients": 3, "acute": False, "course": "stable",
     "tests": {"INR": (1.9, 3.6), "K": None, "TSH": None, "CREA": None}},
    {"code": "J18", "name": "Pneumonia, organism unspecified", "chapter": "Diseases of the respiratory system",
     "department": "Internal Medicine", "age": (40, 90), "patients": 3, "acute": True, "course": "better",
     "tests": {"CRP": (60, 210), "WBC": (11, 19), "NA": None, "CREA": None}},
    {"code": "K76", "name": "Other diseases of liver", "chapter": "Diseases of the digestive system",
     "department": "Internal Medicine", "age": (35, 70), "patients": 2, "acute": False, "course": "better",
     "tests": {"ALT": (65, 190), "GLU": None, "PLT": None, "CRP": None}},
    {"code": "N18", "name": "Chronic kidney disease", "chapter": "Diseases of the genitourinary system",
     "department": "Nephrology", "age": (55, 90), "patients": 4, "acute": False, "course": "stable",
     "tests": {"CREA": (140, 420), "K": (5.3, 6.2), "HGB": (88, 115), "UPROT": (220, 900), "NA": None}},
    {"code": "Z00", "name": "General examination of persons without complaint",
     "chapter": "Factors influencing health status and contact with health services",
     "department": "Internal Medicine", "age": (20, 70), "patients": 4, "acute": False, "course": "better",
     "tests": {"GLU": None, "CREA": None, "ALT": None, "HGB": None, "WBC": None, "TSH": None}},
]

# units: symbol, name, UCUM code, quantity
UNITS = [
    ("mmol/L",   "millimole per litre",                             "mmol/L",    "substance concentration"),
    ("µmol/L",   "micromole per litre",                             "umol/L",    "substance concentration"),
    ("mg/L",     "milligram per litre",                             "mg/L",      "mass concentration"),
    ("g/L",      "gram per litre",                                  "g/L",       "mass concentration"),
    ("ng/L",     "nanogram per litre",                              "ng/L",      "mass concentration"),
    ("mg/L FEU", "milligram fibrinogen equivalent units per litre", "mg{FEU}/L", "mass concentration"),
    ("U/L",      "enzyme unit per litre",                           "U/L",       "catalytic concentration"),
    ("mU/L",     "milli international unit per litre",              "m[IU]/L",   "arbitrary concentration"),
    ("10^9/L",   "billion cells per litre",                         "10*9/L",    "number concentration"),
    ("%",        "percent",                                         "%",         "fraction"),
    ("INR",      "international normalized ratio",                  "{INR}",     "ratio"),
    ("µg/L",     "microgram per litre",                             "ug/L",      "mass concentration"),
    ("pmol/L",   "picomole per litre",                              "pmol/L",    "substance concentration"),
    ("10^12/L",  "trillion cells per litre",                        "10*12/L",   "number concentration"),
    ("fL",       "femtolitre",                                      "fL",        "volume"),
    ("pg",       "picogram",                                        "pg",        "mass"),
    ("mL/min/1.73m²", "millilitre per minute per 1.73 square metre of body surface", "mL/min/{1.73_m2}",
     "volume rate per area"),
]

# step 5, new analyses: code, name, unit, material, LOINC number
NEW_ANALYSES = [
    ("CHOL", "Cholesterol",                "mmol/L", "Serum", "14647-2"),
    ("LDL",  "LDL cholesterol",            "mmol/L", "Serum", "22748-8"),
    ("HDL",  "HDL cholesterol",            "mmol/L", "Serum", "14646-4"),
    ("TRIG", "Triglycerides",              "mmol/L", "Serum", "14927-8"),
    ("AST",  "Aspartate aminotransferase", "U/L",    "Serum", "1920-8"),
    ("GGT",  "Gamma-glutamyltransferase",  "U/L",    "Serum", "2324-2"),
    ("BILI", "Bilirubin total",            "µmol/L", "Serum", "14631-6"),
    ("UREA", "Urea",                       "mmol/L", "Serum", "22664-7"),
    ("CA",   "Calcium",                    "mmol/L", "Serum", "2000-8"),
    ("FERR", "Ferritin",                   "µg/L",   "Serum", "2276-4"),
    ("FT4",  "Free thyroxine",             "pmol/L", "Serum", "14920-3"),
    ("BNP",  "NT-proBNP",                  "ng/L",   "Serum", "33762-6"),
]

# step 6, red blood count (same tube as the hemoglobin)
BLOOD_COUNT = [
    ("ERY",  "Erythrocytes",                              "10^12/L", "EDTA blood", "789-8"),
    ("HCT",  "Hematocrit",                                "%",       "EDTA blood", "4544-3"),
    ("MCV",  "Mean corpuscular volume",                   "fL",      "EDTA blood", "787-2"),
    ("MCH",  "Mean corpuscular hemoglobin",               "pg",      "EDTA blood", "785-6"),
    ("MCHC", "Mean corpuscular hemoglobin concentration", "g/L",     "EDTA blood", "786-4"),
]

# step 7: the eGFR is calculated from the creatinine
EGFR = ("EGFR", "eGFR (CKD-EPI 2021)", "mL/min/1.73m²", "Serum", "98979-8")

# step 9, accounts of the website: user name, full name, role
# the passwords are not in git, they are in instance/demo_users.cnf
APP_USERS = [
    ("noor",     "Noor Vinnai",  "staff"),
    ("abdullah", "Dr. Abdullah Kahraman", "admin"),  # my teacher
]
DEMO_PASSWORDS = Path(__file__).resolve().parent / "instance" / "demo_users.cnf"

# step 8, diagnoses of the inpatients (one patient each), tests twice a day for one week
INPATIENTS = ["A41", "J18", "I21", "N18", "E11", "I26", "K76", "E87"]

# which of the new analyses are ordered for which diagnosis
EXTRA_TESTS = {
    "A41": {"BILI": (24, 55), "UREA": (9, 20)},
    "D50": {"FERR": (4, 22)},
    "D69": {"FERR": None},
    "E03": {"FT4": (5.0, 10.5), "CHOL": (5.5, 7.0)},
    "E05": {"FT4": (26, 48)},
    "E11": {"CHOL": (5.6, 7.4), "LDL": (3.4, 4.9), "HDL": (0.7, 0.95), "TRIG": (2.0, 4.5)},
    "E87": {"UREA": None, "CA": None},
    "I21": {"CHOL": (5.5, 7.5), "LDL": (3.5, 5.2), "BNP": (300, 2500)},
    "I26": {"BNP": (200, 1500)},
    "I48": {"BNP": (400, 3000), "CA": None},
    "J18": {"UREA": None},
    "K76": {"AST": (55, 160), "GGT": (90, 380), "BILI": (24, 60)},
    "N18": {"UREA": (10, 28), "CA": (1.85, 2.10)},
    "Z00": {"CHOL": None, "LDL": None, "HDL": None, "TRIG": None, "AST": None, "CA": None},
}

# for the old orders: the first rule that fits gives the diagnosis. (analysis, flag) -> ICD-10 code
RULES = [("TROP", "H", "I21"), ("DDIM", "H", "I26"), ("GLU", "H", "E11"), ("HBA1C", "H", "E11"),
         ("TSH", "H", "E03"), ("TSH", "L", "E05"), ("CREA", "H", "N18"), ("UPROT", "H", "N18"),
         ("INR", "H", "I48"), ("HGB", "L", "D50"), ("PLT", "L", "D69"), ("CRP", "H", "J18"),
         ("ALT", "H", "K76"), ("NA", "L", "E87"), ("K", "L", "E87")]
# nothing abnormal: the usual diagnosis of the department
DEPARTMENT_DEFAULT = {"Cardiology": "I48", "Nephrology": "N18", "Endocrinology": "E11", "Hematology": "D50",
                      "Emergency Medicine": "J18", "Internal Medicine": "Z00"}

MEN = ["Peter", "Daniel", "Stefan", "Urs", "Markus", "Andreas", "Christian", "Martin", "Patrick", "Michael",
       "Bruno", "Roland", "Fabian", "Simon", "Noah", "Luca", "Walter", "Kurt", "Heinz", "Rolf"]
WOMEN = ["Anna", "Maria", "Ursula", "Ruth", "Elisabeth", "Monika", "Sandra", "Nicole", "Claudia", "Barbara",
         "Julia", "Sarah", "Lara", "Elena", "Verena", "Erika", "Heidi", "Silvia", "Petra", "Karin"]
FAMILY_NAMES = ["Hofmann", "Bachmann", "Lüthi", "Kunz", "Frey", "Ammann", "Bieri", "Egli", "Hess", "Stalder",
                "Wenger", "Zürcher", "Vogel", "Koch", "Lehmann", "Aebi", "Kaufmann", "Arnold", "Sutter",
                "Portmann", "Christen", "Blaser", "Jost", "Rüegg", "Tanner", "Leuenberger", "Schär", "Furrer"]


# ---------- helpers ----------

def insert(cursor, table, row):
    # INSERT one row (dictionary column -> value), returns the new ID
    columns = ", ".join(row)
    marks = ", ".join(["%s"] * len(row))
    cursor.execute(f"INSERT INTO {table} ({columns}) VALUES ({marks})", list(row.values()))
    return cursor.lastrowid


def minutes(start, shortest, longest):
    # a time some minutes after start
    return start + timedelta(minutes=random.randint(shortest, longest), seconds=random.randint(0, 59))


def normal_value(code):
    # a value inside the reference range
    low, high, decimals, instruments = ANALYSES[code]
    if low == 0:  # CRP, troponin ...: healthy people have low values
        return random.uniform(0.05 * high, 0.6 * high)
    return random.uniform(low + 0.2 * (high - low), high - 0.2 * (high - low))


def next_value(code, limits, previous, course, step=None):
    # the value of an analysis at the next order of the same patient
    if limits is None:  # normal for this diagnosis
        return normal_value(code)
    if previous is None:  # first order: abnormal
        return random.uniform(limits[0], limits[1])
    if course == "stable":  # chronic: stays abnormal
        return min(max(previous * random.uniform(0.9, 1.12), limits[0]), limits[1])
    target = normal_value(code)  # better: a part of the way back to normal
    slowest, fastest = step or (0.3, 0.6)
    return previous + (target - previous) * random.uniform(slowest, fastest)


def as_text(code, value):
    # the value as the instrument writes it
    if code == "CRP" and value < 0.6:
        return "<0.6"
    if code == "TROP" and value < 3:
        return "<3"
    return f"{value:.{ANALYSES[code][2]}f}"


def flag_of(code, text):
    # N = normal, H = high, L = low
    if text.startswith("<"):
        return "N"
    low, high = ANALYSES[code][0], ANALYSES[code][1]
    if float(text) > high:
        return "H"
    if float(text) < low:
        return "L"
    return "N"


# ---------- step 1: new tables ----------

def create_tables(cursor):
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS diagnoses (
            icd10_code      VARCHAR(10)  NOT NULL,
            diagnosis_name  VARCHAR(150) NOT NULL,
            chapter         VARCHAR(150) NOT NULL,
            PRIMARY KEY (icd10_code)
        )""")
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS order_diagnoses (
            order_id    INT         NOT NULL,
            icd10_code  VARCHAR(10) NOT NULL,
            PRIMARY KEY (order_id, icd10_code),
            CONSTRAINT fk_od_order     FOREIGN KEY (order_id)   REFERENCES lab_orders (order_id),
            CONSTRAINT fk_od_diagnosis FOREIGN KEY (icd10_code) REFERENCES diagnoses (icd10_code)
        )""")
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS units (
            unit_id    INT          NOT NULL AUTO_INCREMENT,
            symbol     VARCHAR(30)  NOT NULL,
            unit_name  VARCHAR(100) NOT NULL,
            ucum_code  VARCHAR(30)  NOT NULL,
            quantity   VARCHAR(50)  NOT NULL,
            PRIMARY KEY (unit_id),
            UNIQUE (symbol)
        )""")
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS app_users (
            user_id        INT          NOT NULL AUTO_INCREMENT,
            username       VARCHAR(30)  NOT NULL,
            full_name      VARCHAR(100) NOT NULL,
            password_hash  VARCHAR(255) NOT NULL,
            role           VARCHAR(20)  NOT NULL,
            PRIMARY KEY (user_id),
            UNIQUE (username)
        )""")
    # analyses gets a foreign key to units (only if the column is not there yet)
    cursor.execute("""SELECT COUNT(*) FROM information_schema.columns
                      WHERE table_schema = DATABASE() AND table_name = 'analyses' AND column_name = 'unit_id'""")
    if cursor.fetchone()[0] == 0:
        cursor.execute("""ALTER TABLE analyses
                          ADD COLUMN unit_id INT NULL,
                          ADD CONSTRAINT fk_analyses_unit FOREIGN KEY (unit_id) REFERENCES units (unit_id)""")


def add_units(cursor):
    # fill the table units and connect every analysis with its unit
    for symbol, name, ucum_code, quantity in UNITS:
        insert(cursor, "units", {"symbol": symbol, "unit_name": name, "ucum_code": ucum_code, "quantity": quantity})
    # until now the unit was a text in analyses.unit: find the row of units with the same text
    cursor.execute("UPDATE analyses a JOIN units u ON u.symbol = a.unit SET a.unit_id = u.unit_id")
    cursor.execute("SELECT analysis_code FROM analyses WHERE unit IS NOT NULL AND unit_id IS NULL")
    missing = [row[0] for row in cursor.fetchall()]
    if missing:
        raise ValueError(f"no unit found for the analyses {missing}: add their unit to UNITS")
    return len(UNITS)


# ---------- step 2: diagnosis for the old orders ----------

def diagnose_old_orders(cursor):
    cursor.execute("""SELECT o.order_id, d.department FROM lab_orders o
                      JOIN doctors d ON d.doctor_id = o.doctor_id ORDER BY o.order_id""")
    orders = cursor.fetchall()
    for order_id, department in orders:
        cursor.execute("""
            SELECT a.analysis_code, m.instrument_flag
            FROM order_items oi
            JOIN analyses a     ON a.analysis_id    = oi.analysis_id
            JOIN measurements m ON m.order_item_id  = oi.order_item_id
            JOIN results r      ON r.measurement_id = m.measurement_id
            WHERE oi.order_id = %s AND r.validation_status = 'Validated'""", (order_id,))
        found = set(cursor.fetchall())  # {("GLU", "H"), ("TSH", "N")}
        code = DEPARTMENT_DEFAULT.get(department, "Z00")
        for analysis, flag, diagnosis in RULES:
            if (analysis, flag) in found:
                code = diagnosis
                break
        insert(cursor, "order_diagnoses", {"order_id": order_id, "icd10_code": code})
    return len(orders)


# ---------- step 3: new patients with orders ----------

def new_patient(cursor, diagnosis, used_names):
    # invent a patient whose age fits the diagnosis
    women_more_often = 0.8 if diagnosis["code"] in ("D50", "E03", "E05") else 0.5
    sex = "female" if random.random() < women_more_often else "male"
    while True:
        first = random.choice(WOMEN if sex == "female" else MEN)
        last = random.choice(FAMILY_NAMES)
        if (first, last) not in used_names:
            used_names.add((first, last))
            break
    age = random.randint(diagnosis["age"][0], diagnosis["age"][1])
    born = date(2026 - age, 1, 1) + timedelta(days=random.randint(0, 330))
    return insert(cursor, "patients", {"first_name": first, "last_name": last, "date_of_birth": born, "sex": sex})


def order_times(diagnosis):
    # when the patient comes: acute = every few hours, else every few weeks
    if diagnosis["acute"]:
        time = datetime(2026, 8, 10) + timedelta(days=random.randint(0, 100), hours=random.randint(0, 23),
                                                 minutes=random.randint(0, 59))
        gaps = [timedelta(hours=random.randint(8, 36)) for visit in range(random.randint(2, 4))]
    elif diagnosis["code"] == "Z00":  # healthy: one or two check-ups
        time = datetime(2026, 8, 3) + timedelta(days=random.randint(0, 100), hours=random.randint(7, 16),
                                                minutes=random.randint(0, 59))
        gaps = [timedelta(days=random.randint(20, 60)) for visit in range(random.randint(0, 1))]
    else:
        time = datetime(2026, 8, 3) + timedelta(days=random.randint(0, 45), hours=random.randint(7, 16),
                                                minutes=random.randint(0, 59))
        gaps = [timedelta(days=random.randint(12, 30), minutes=random.randint(-90, 90))
                for visit in range(random.randint(3, 6))]
    times = [time]
    for gap in gaps:
        time = time + gap
        if time <= LAST_DAY:
            times.append(time)
    return times


def add_order(cursor, patient_id, diagnosis, time, first_order, previous, lookup, barcodes):
    # one lab order: order -> order items -> samples -> measurements -> results -> transmissions
    priority = "Routine"
    if diagnosis["acute"]:
        priority = random.choice(["STAT", "Urgent"]) if first_order else random.choice(["Urgent", "Routine"])
    order_id = insert(cursor, "lab_orders", {
        "patient_id": patient_id, "doctor_id": random.choice(lookup["doctors"][diagnosis["department"]]),
        "order_time": time, "priority": priority, "status": "Completed"})
    insert(cursor, "order_diagnoses", {"order_id": order_id, "icd10_code": diagnosis["code"]})

    # the important analyses always, the normal ones not at every follow-up
    codes = [code for code, limits in diagnosis["tests"].items()
             if limits is not None or first_order or random.random() < 0.6]

    samples = {}  # material -> (sample_id, time the sample arrived in the lab)
    for code in codes:
        add_result(cursor, order_id, time, code, diagnosis["tests"][code], diagnosis["course"], previous,
                   first_order, samples, lookup, barcodes)
    return len(codes)


def add_result(cursor, order_id, order_time, code, limits, course, previous, first_order, samples, lookup,
               barcodes, value=None, step=None):
    # one analysis of an order: order item, sample, measurement, result and transmissions
    analysis_id, material = lookup["analyses"][code]
    item_id = insert(cursor, "order_items", {"order_id": order_id, "analysis_id": analysis_id,
                                             "status": "Validated"})
    if material not in samples:  # one tube per material
        collected = minutes(order_time, 15, 45)
        received = minutes(collected, 20, 55)
        day = f"{collected:%y%m%d}"
        barcodes[day] = barcodes.get(day, 0) + 1
        sample_id = insert(cursor, "samples", {
            "order_id": order_id, "sample_barcode": f"S{day}{barcodes[day]:04d}", "material": material,
            "collection_time": collected, "received_time": received, "sample_status": "Received"})
        samples[material] = (sample_id, received)
    sample_id, received = samples[material]

    if value is None:
        value = next_value(code, limits, previous.get(code), course, step)
    previous[code] = value
    text = as_text(code, value)
    measured = minutes(received, 20, 150)
    measurement_id = insert(cursor, "measurements", {
        "order_item_id": item_id, "sample_id": sample_id, "instrument_id": random.choice(ANALYSES[code][3]),
        "measured_value": text, "measurement_time": measured, "instrument_flag": flag_of(code, text)})

    comment = None
    if not first_order and random.random() < 0.12:
        comment = random.choice(["Delta-Check ok", "Vorwert vergleichbar"])
    validated = minutes(measured, 40, 180)
    result_id = insert(cursor, "results", {
        "measurement_id": measurement_id, "technician_id": random.choice(lookup["technicians"]),
        "final_value": text, "validation_status": "Validated", "validation_time": validated, "comment": comment})

    # the result is sent to the hospital system, sometimes also to the patient dossier
    targets = ["HIS", "EPD"] if random.random() < 0.3 else ["HIS"]
    for target in targets:
        insert(cursor, "transmissions", {
            "result_id": result_id, "target_system": target, "message_type": "ORU^R01",
            "transmission_time": validated + timedelta(seconds=random.randint(20, 60)), "status": "Acknowledged"})


def read_lookup(cursor):
    # IDs that are already in the database
    lookup = {"doctors": {}, "analyses": {}}
    cursor.execute("SELECT doctor_id, department FROM doctors ORDER BY doctor_id")
    for doctor_id, department in cursor.fetchall():
        lookup["doctors"].setdefault(department, []).append(doctor_id)
    cursor.execute("SELECT analysis_code, analysis_id, sample_type FROM analyses ORDER BY analysis_id")
    for code, analysis_id, material in cursor.fetchall():
        lookup["analyses"][code] = (analysis_id, material)
    cursor.execute("SELECT technician_id FROM technicians ORDER BY technician_id")
    lookup["technicians"] = [row[0] for row in cursor.fetchall()]
    return lookup


def add_diagnoses_and_patients(cursor):
    for diagnosis in DIAGNOSES:
        insert(cursor, "diagnoses", {"icd10_code": diagnosis["code"], "diagnosis_name": diagnosis["name"],
                                     "chapter": diagnosis["chapter"]})
    old_orders = diagnose_old_orders(cursor)

    lookup = read_lookup(cursor)
    cursor.execute("SELECT first_name, last_name FROM patients")
    used_names = set(cursor.fetchall())
    barcodes = read_barcodes(cursor)

    patients = orders = results = 0
    for diagnosis in DIAGNOSES:
        for number in range(diagnosis["patients"]):
            patient_id = new_patient(cursor, diagnosis, used_names)
            patients += 1
            previous = {}  # last value of every analysis of this patient
            for position, time in enumerate(order_times(diagnosis)):
                results += add_order(cursor, patient_id, diagnosis, time, position == 0, previous,
                                     lookup, barcodes)
                orders += 1
    print(f"ADDED: {len(DIAGNOSES)} diagnoses, a diagnosis for {old_orders} old orders,")
    print(f"       {patients} patients, {orders} lab orders, {results} validated results")


def read_barcodes(cursor):
    # last barcode number of every day, so the new barcodes are unique
    cursor.execute("SELECT SUBSTRING(sample_barcode, 2, 6), MAX(SUBSTRING(sample_barcode, 8)) "
                   "FROM samples GROUP BY 1")
    return {day: int(number) for day, number in cursor.fetchall()}


# ---------- step 5: more analyses ----------

def unit_id_of(cursor, symbol):
    # the ID of a unit
    cursor.execute("SELECT unit_id FROM units WHERE symbol = %s", (symbol,))
    row = cursor.fetchone()
    if row:
        return row[0]
    for unit_symbol, name, ucum_code, quantity in UNITS:
        if unit_symbol == symbol:
            return insert(cursor, "units", {"symbol": symbol, "unit_name": name, "ucum_code": ucum_code,
                                            "quantity": quantity})
    raise ValueError(f"the unit {symbol} is not in the list UNITS")


def fetch_loinc(loinc_num):
    # ask the LOINC web API for one LOINC number
    address = LOINC_API + "?" + urllib.parse.urlencode({
        "type": "question", "terms": "", "q": f'LOINC_NUM:"{loinc_num}"',
        "df": "LOINC_NUM,LONG_COMMON_NAME", "ef": "COMPONENT,PROPERTY,METHOD_TYP,SHORTNAME,units"})
    with urllib.request.urlopen(address, timeout=30) as response:
        # answer format: [total, [codes], {field: [values]}, [[display fields]]]
        total, codes, extra, display = json.load(response)[:4]
    if loinc_num not in codes:
        raise ValueError(f"LOINC does not know the number {loinc_num}")
    position = codes.index(loinc_num)
    return {"long_common_name": display[position][1], "short_name": extra["SHORTNAME"][position] or None,
            "component": extra["COMPONENT"][position], "property": extra["PROPERTY"][position] or None,
            "method": extra["METHOD_TYP"][position] or None,
            "units": [unit["unit"] for unit in (extra["units"][position] or []) if unit.get("unit")]}


def add_analysis(cursor, code, name, unit, material, loinc_num):
    # one new analysis with its unit and its LOINC code from the API
    unit_id = unit_id_of(cursor, unit)
    analysis_id = insert(cursor, "analyses", {"analysis_code": code, "analysis_name": name, "unit": unit,
                                              "sample_type": material, "unit_id": unit_id})
    loinc = fetch_loinc(loinc_num)
    cursor.execute("SELECT ucum_code FROM units WHERE unit_id = %s", (unit_id,))
    same_unit = cursor.fetchone()[0] in loinc["units"]  # LOINC uses the same unit as the lab
    insert(cursor, "loinc_codes", {
        "loinc_num": loinc_num, "analysis_id": analysis_id, "long_common_name": loinc["long_common_name"],
        "short_name": loinc["short_name"], "component": loinc["component"], "property": loinc["property"],
        "method": loinc["method"], "loinc_unit": loinc["units"][0] if loinc["units"] else None,
        "unit_matches_lab": 1 if same_unit else 0, "is_preferred": 1,
        "loaded_at": datetime.now().replace(microsecond=0)})


def add_more_analyses(cursor):
    # twelve more analyses with LOINC code, and results for them in the orders of step 3
    random.seed(2027)  # own seed, so the step gives the same data when it runs alone
    for code, name, unit, material, loinc_num in NEW_ANALYSES:
        add_analysis(cursor, code, name, unit, material, loinc_num)

    # results for the new analyses, depending on the diagnosis
    lookup = read_lookup(cursor)
    barcodes = read_barcodes(cursor)
    courses = {diagnosis["code"]: diagnosis["course"] for diagnosis in DIAGNOSES}
    cursor.execute("""
        SELECT o.order_id, o.patient_id, o.order_time, od.icd10_code
        FROM lab_orders o
        JOIN order_diagnoses od ON od.order_id = o.order_id
        WHERE o.order_id > %s AND o.status = 'Completed'
        ORDER BY o.patient_id, o.order_time, o.order_id""", (LAST_OLD_ORDER,))
    results = 0
    last_patient = None
    for order_id, patient_id, order_time, icd10_code in cursor.fetchall():
        first_order = patient_id != last_patient
        if first_order:
            previous = {}  # last value of every analysis of this patient
            last_patient = patient_id
        # the tubes that the order already has
        cursor.execute("SELECT material, sample_id, received_time FROM samples WHERE order_id = %s "
                       "ORDER BY sample_id", (order_id,))
        samples = {}
        for material, sample_id, received in cursor.fetchall():
            samples.setdefault(material, (sample_id, received))
        for code, limits in EXTRA_TESTS.get(icd10_code, {}).items():
            # the important analyses always, the normal ones not at every follow-up
            if limits is not None or first_order or random.random() < 0.6:
                add_result(cursor, order_id, order_time, code, limits, courses[icd10_code], previous,
                           first_order, samples, lookup, barcodes)
                results += 1
    return len(NEW_ANALYSES), results


# ---------- step 6: red blood count ----------

def blood_count(hb, cell_volume, concentration):
    # the five values of the red blood count, calculated from the hemoglobin (g/L)
    mcv = cell_volume + random.uniform(-1, 1)  # fL
    mchc = concentration + random.uniform(-4, 4)  # g/L
    hematocrit = hb / mchc * 100  # %
    erythrocytes = hematocrit * 10 / mcv  # 10^12/L
    mch = hb / erythrocytes  # pg
    return {"ERY": erythrocytes, "HCT": hematocrit, "MCV": mcv, "MCH": mch, "MCHC": mchc}


def add_blood_count(cursor):
    # red blood count for every hemoglobin result of step 3
    random.seed(2028)  # own seed
    for code, name, unit, material, loinc_num in BLOOD_COUNT:
        add_analysis(cursor, code, name, unit, material, loinc_num)

    lookup = read_lookup(cursor)
    barcodes = read_barcodes(cursor)
    cursor.execute("""
        SELECT o.order_id, o.patient_id, o.order_time, od.icd10_code, r.final_value, s.sample_id, s.received_time
        FROM results r
        JOIN measurements m ON m.measurement_id = r.measurement_id
        JOIN samples s      ON s.sample_id      = m.sample_id
        JOIN order_items oi ON oi.order_item_id = m.order_item_id
        JOIN analyses a     ON a.analysis_id    = oi.analysis_id
        JOIN lab_orders o   ON o.order_id       = oi.order_id
        JOIN order_diagnoses od ON od.order_id  = o.order_id
        WHERE a.analysis_code = 'HGB' AND r.validation_status = 'Validated' AND o.order_id > %s
        ORDER BY o.patient_id, o.order_time, o.order_id""", (LAST_OLD_ORDER,))
    results = 0
    last_patient = None
    for order_id, patient_id, order_time, icd10_code, hemoglobin, sample_id, received in cursor.fetchall():
        first_order = patient_id != last_patient
        if first_order:
            last_patient = patient_id
            previous = {}
            if icd10_code == "D50":  # iron deficiency: small and pale red cells
                cell_volume, concentration = random.uniform(66, 78), random.uniform(292, 318)
            else:
                cell_volume, concentration = random.uniform(84, 95), random.uniform(325, 350)
        elif icd10_code == "D50":  # with iron therapy the cells get bigger again
            cell_volume += random.uniform(3, 6)
            concentration += random.uniform(5, 10)
        values = blood_count(float(hemoglobin), cell_volume, concentration)
        samples = {"EDTA blood": (sample_id, received)}  # the tube of the hemoglobin
        for code, value in values.items():
            add_result(cursor, order_id, order_time, code, None, None, previous, first_order, samples, lookup,
                       barcodes, value=value)
            results += 1
    return len(BLOOD_COUNT), results


# ---------- step 7: eGFR ----------

def egfr(creatinine, age, sex):
    # kidney function with the formula CKD-EPI 2021
    if sex == "female":
        kappa, alpha, factor = 0.7, -0.241, 1.012
    else:
        kappa, alpha, factor = 0.9, -0.302, 1.0
    ratio = creatinine / 88.4 / kappa  # 88.4: µmol/L -> mg/dL
    return 142 * min(ratio, 1) ** alpha * max(ratio, 1) ** -1.2 * 0.9938 ** age * factor


def age_at(born, day):
    # age in full years at this day
    years = day.year - born.year
    if (day.month, day.day) < (born.month, born.day):
        years -= 1
    return years


def add_egfr(cursor):
    # new analysis eGFR, one result for every creatinine result of step 3
    random.seed(2029)  # own seed
    add_analysis(cursor, *EGFR)
    lookup = read_lookup(cursor)
    barcodes = read_barcodes(cursor)
    cursor.execute("""
        SELECT o.order_id, o.patient_id, o.order_time, p.date_of_birth, p.sex, r.final_value,
               s.sample_id, s.received_time
        FROM results r
        JOIN measurements m ON m.measurement_id = r.measurement_id
        JOIN samples s      ON s.sample_id      = m.sample_id
        JOIN order_items oi ON oi.order_item_id = m.order_item_id
        JOIN analyses a     ON a.analysis_id    = oi.analysis_id
        JOIN lab_orders o   ON o.order_id       = oi.order_id
        JOIN patients p     ON p.patient_id     = o.patient_id
        WHERE a.analysis_code = 'CREA' AND r.validation_status = 'Validated' AND o.order_id > %s
              AND p.sex IS NOT NULL
        ORDER BY o.patient_id, o.order_time, o.order_id""", (LAST_OLD_ORDER,))
    results = 0
    last_patient = None
    for order_id, patient_id, order_time, born, sex, creatinine, sample_id, received in cursor.fetchall():
        first_order = patient_id != last_patient
        last_patient = patient_id
        value = egfr(float(creatinine), age_at(born, order_time), sex)
        add_result(cursor, order_id, order_time, "EGFR", None, None, {}, first_order,
                   {"Serum": (sample_id, received)}, lookup, barcodes, value=value)
        results += 1
    return results


# ---------- step 8: inpatients ----------

def add_inpatients(cursor):
    # eight patients who stay one week in the hospital
    random.seed(2030)  # own seed
    lookup = read_lookup(cursor)
    barcodes = read_barcodes(cursor)
    cursor.execute("SELECT first_name, last_name FROM patients")
    used_names = set(cursor.fetchall())
    by_code = {diagnosis["code"]: diagnosis for diagnosis in DIAGNOSES}

    orders = results = 0
    for code in INPATIENTS:
        diagnosis = by_code[code]
        tests = dict(diagnosis["tests"])
        tests.update(EXTRA_TESTS.get(code, {}))  # all analyses of the diagnosis
        patient_id = new_patient(cursor, diagnosis, used_names)
        cursor.execute("SELECT date_of_birth, sex FROM patients WHERE patient_id = %s", (patient_id,))
        born, sex = cursor.fetchone()
        if code == "D50":
            cell_volume, concentration = random.uniform(66, 78), random.uniform(292, 318)
        else:
            cell_volume, concentration = random.uniform(84, 95), random.uniform(325, 350)

        admission = datetime(2026, 11, 2) + timedelta(days=random.randint(0, 18))
        previous = {}  # last value of every analysis of this patient
        for day in range(7):
            for hour in (6, 17):  # morning and evening
                time = admission + timedelta(days=day, hours=hour, minutes=random.randint(0, 59))
                first_order = day == 0 and hour == 6
                order_id = insert(cursor, "lab_orders", {
                    "patient_id": patient_id, "doctor_id": random.choice(lookup["doctors"][diagnosis["department"]]),
                    "order_time": time, "priority": "Urgent" if first_order else "Routine", "status": "Completed"})
                insert(cursor, "order_diagnoses", {"order_id": order_id, "icd10_code": code})
                orders += 1

                samples = {}
                # the important analyses always, the normal ones only sometimes
                for analysis, limits in tests.items():
                    if limits is None and not first_order and random.random() > 0.3:
                        continue
                    add_result(cursor, order_id, time, analysis, limits, diagnosis["course"], previous,
                               first_order, samples, lookup, barcodes, step=(0.12, 0.3))
                    results += 1
                    if analysis == "CREA":  # eGFR comes with the creatinine
                        value = egfr(float(as_text("CREA", previous["CREA"])), age_at(born, time), sex)
                        add_result(cursor, order_id, time, "EGFR", None, None, {}, first_order, samples,
                                   lookup, barcodes, value=value)
                        results += 1
                    if analysis == "HGB":  # red blood count comes with the hemoglobin
                        hb = float(as_text("HGB", previous["HGB"]))
                        for count_code, value in blood_count(hb, cell_volume, concentration).items():
                            add_result(cursor, order_id, time, count_code, None, None, {}, first_order,
                                       samples, lookup, barcodes, value=value)
                            results += 1
    return len(INPATIENTS), orders, results


# ---------- step 9: accounts ----------

def demo_password(username):
    # the password of a demo account, from instance/demo_users.cnf (not in git). The file looks like this:
    # [demo_users]
    # noor = the password
    config = configparser.ConfigParser(interpolation=None)
    config.read(DEMO_PASSWORDS, encoding="utf-8")
    if not config.has_option("demo_users", username):
        sys.exit(f"No password for {username} in {DEMO_PASSWORDS}")
    return config.get("demo_users", username)


def add_app_users(cursor):
    # the accounts for the login
    for username, full_name, role in APP_USERS:
        insert(cursor, "app_users", {"username": username, "full_name": full_name, "role": role,
                                     "password_hash": generate_password_hash(demo_password(username))})
    return len(APP_USERS)


def is_empty(cursor, table):
    cursor.execute(f"SELECT COUNT(*) FROM {table}")
    return cursor.fetchone()[0] == 0


def main():
    connection = admin_connection()
    cursor = connection.cursor()
    create_tables(cursor)
    try:
        if is_empty(cursor, "diagnoses"):
            add_diagnoses_and_patients(cursor)
        else:
            print("The diagnoses and patients are already in the database.")
        if is_empty(cursor, "units"):
            print(f"ADDED: {add_units(cursor)} units, every analysis has its unit_id")
        else:
            print("The units are already in the database.")
        cursor.execute("SELECT COUNT(*) FROM analyses WHERE analysis_code = %s", (NEW_ANALYSES[0][0],))
        if cursor.fetchone()[0] == 0:
            analyses, results = add_more_analyses(cursor)
            print(f"ADDED: {analyses} analyses with their LOINC code, {results} validated results for them")
        else:
            print("The additional analyses are already in the database.")
        cursor.execute("SELECT COUNT(*) FROM analyses WHERE analysis_code = %s", (BLOOD_COUNT[0][0],))
        if cursor.fetchone()[0] == 0:
            analyses, results = add_blood_count(cursor)
            print(f"ADDED: {analyses} analyses of the red blood count, {results} validated results for them")
        else:
            print("The red blood count is already in the database.")
        cursor.execute("SELECT COUNT(*) FROM analyses WHERE analysis_code = %s", (EGFR[0],))
        if cursor.fetchone()[0] == 0:
            print(f"ADDED: the analysis eGFR, {add_egfr(cursor)} validated results calculated from the creatinine")
        else:
            print("The eGFR is already in the database.")
        # the inpatients are already there if there are more patients than after step 3
        cursor.execute("SELECT COUNT(*) FROM patients")
        if cursor.fetchone()[0] <= 24 + sum(diagnosis["patients"] for diagnosis in DIAGNOSES):
            patients, orders, results = add_inpatients(cursor)
            print(f"ADDED: {patients} inpatients, {orders} lab orders (two a day for one week), "
                  f"{results} validated results")
        else:
            print("The inpatients are already in the database.")
        if is_empty(cursor, "app_users"):
            print(f"ADDED: {add_app_users(cursor)} accounts for the login of the website")
        else:
            print("The accounts are already in the database.")
        connection.commit()  # everything or nothing
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    print("Next:  flask --app app setup   (rights of the web user on the new tables)")


if __name__ == "__main__":
    main()
