# The pages of the website. create_app() in app.py registers them.

from datetime import datetime

from flask import Blueprint, current_app, redirect, render_template, request, url_for

from auth import login_required, names_allowed, search_is_public
from queries import (SEARCH_FIELDS, all_analyses, all_departments, all_diagnoses, all_doctors, all_technicians,
                     all_units, cumulative_report, doctor_name, find_matches, find_results, load_analysis,
                     load_diagnosis, load_patient, read_filters, statistics, summary, technician_name)

bp = Blueprint("pages", __name__)

# for the contact page
AUTHOR = "Noor Vinnai"
CONTACT_EMAIL = "noor.vinnai@students.fhnw.ch"
GITHUB_URL = "https://github.com/Noorfhnw/lims-patient-results"


@bp.route("/")
def home():
    view = request.args.get("view", "diagnoses")
    if view not in ("diagnoses", "analyses", "activity"):
        view = "diagnoses"
    return render_template("home.html", stats=statistics(), view=view,
                           diagnoses=all_diagnoses() if view == "diagnoses" else [],
                           departments=all_departments() if view == "activity" else [],
                           analyses=all_analyses() if view == "analyses" else [])


@bp.route("/search")
@bp.route("/search/<path:term>")
def search(term=""):
    # result page, examples:  /search/glucose?flag=abnormal   /search?doctor=3   /search/glucose?page=2
    filters = read_filters()
    typed = request.args.get("q", "").strip().strip("/")
    if typed:  # the form sends ?q=..., forward to /search/<term>
        return redirect(url_for("pages.search", term=typed, **filters))

    # a visitor can search the statistics, but not for a person
    if not names_allowed() and not search_is_public(term, filters):
        return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))

    # no list without a search
    searched = bool(term or filters.keys() - {"field"})
    rows = find_results(term, filters) if searched else []

    # split the hits into pages of 25
    size = current_app.config["PAGE_SIZE"]
    pages = max(1, (len(rows) + size - 1) // size)
    page = request.args.get("page", 1, type=int)
    page = min(max(page, 1), pages)
    first = (page - 1) * size
    return render_template("results.html", term=term, filters=filters, searched=searched,
                           heading=search_heading(term, filters) if searched else "Search",
                           matches=find_matches(term, filters.get("field")),
                           rows=rows[first:first + size] if names_allowed() else [], first_row=first + 1,
                           page=page, pages=pages, summary=summary(rows))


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
        parts.append("ordered by " + (doctor_name(filters["doctor"]) or "an unknown doctor"))
    if "technician" in filters:
        parts.append("validated by " + (technician_name(filters["technician"]) or "an unknown technician"))
    # "from 01.09.2026 to 30.09.2026"
    period = []
    if "start" in filters:
        period.append("from " + format_day(datetime.strptime(filters["start"], "%Y-%m-%d")))
    if "end" in filters:
        period.append("to " + format_day(datetime.strptime(filters["end"], "%Y-%m-%d")))
    if period:
        parts.append(" ".join(period))
    return ", ".join(parts)


@bp.route("/staff")
@login_required
def staff():
    # doctors and technicians
    return render_template("staff.html", doctors=all_doctors(), technicians=all_technicians())


@bp.route("/diagnosis/<code>")
def diagnosis(code):
    # one diagnosis. A visitor sees the numbers, the patients are only for users
    entry = load_diagnosis(code)
    patient_count = len(entry["patients"])
    if not names_allowed():
        entry["patients"] = []
    return render_template("diagnosis.html", diagnosis=entry, summary=summary(entry["results"]),
                           patient_count=patient_count)


@bp.route("/patient/<int:patient_id>")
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


@bp.route("/analysis/<code>")
def analysis(code):
    # one analysis with the links to LOINC, UniProt and ChEBI
    entry = load_analysis(code)
    numbers = summary(entry["results"])
    patients = sorted({(r["patient"], r["patient_id"]) for r in entry["results"]})
    if not names_allowed():
        entry["results"] = []
        patients = []
    return render_template("analysis.html", analysis=entry, summary=numbers, patients=patients)


@bp.route("/help")
def help_page():
    return render_template("help.html", units=all_units())


@bp.route("/about")
def about():
    return render_template("about.html", stats=statistics())


@bp.route("/contact")
def contact():
    return render_template("contact.html", author=AUTHOR, email=CONTACT_EMAIL, github=GITHUB_URL)


# date formats for the templates, used like {{ order.order_time|day }}
@bp.app_template_filter("day")
def format_day(value):
    # 05.10.2026
    return f"{value:%d.%m.%Y}" if value else ""


@bp.app_template_filter("minute")
def format_minute(value):
    # 05.10.2026 14:30
    return f"{value:%d.%m.%Y %H:%M}" if value else ""


@bp.app_template_filter("clock")
def format_clock(value):
    # 14:30
    return f"{value:%H:%M}" if value else ""
