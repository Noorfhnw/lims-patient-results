# REST API of the website: the same data as the pages, as JSON.
# Every address starts with /api, for example /api/search/glucose or /api/patients/9

from flask import Blueprint, abort, jsonify, request

import queries
from auth import PUBLIC_FIELDS, current_user, login_required, names_allowed, search_is_public

bp = Blueprint("api", __name__, url_prefix="/api")


@bp.route("/statistics")
def statistics():
    return jsonify(queries.statistics())


@bp.route("/search")
@bp.route("/search/<path:term>")
def search(term=""):
    # the search hits with their statistics
    filters = queries.read_filters()
    if not names_allowed() and not search_is_public(term, filters):
        abort(401, "Log in first, or send the name and the password of an account (curl -u name).")
    rows = queries.find_results(term, filters)
    data = {"term": term, "filters": filters}
    data.update(queries.chart_numbers(rows))
    data["results"] = rows if (current_user() and (term or filters.keys() - {"field"})) else []
    return jsonify(data)


@bp.route("/suggest/<path:term>")
def suggest(term):
    # suggestions for the search field
    matches = queries.find_matches(term.strip(), request.args.get("field"))
    if not names_allowed():
        public_types = [queries.SEARCH_FIELDS[field][0] for field in PUBLIC_FIELDS]
        matches = [match for match in matches if match["type"] in public_types]
    return jsonify(matches)


@bp.route("/options/<field>")
def options(field):
    # all entries of one search field
    if field not in queries.OPTIONS:
        abort(404, f"There is no search field {field}.")
    if not names_allowed() and field not in PUBLIC_FIELDS:
        abort(401, "Log in first, or send the name and the password of an account (curl -u name).")
    return jsonify(queries.all_options(field))


@bp.route("/doctors")
@login_required
def doctors():
    return jsonify(queries.all_doctors())


@bp.route("/technicians")
@login_required
def technicians():
    return jsonify(queries.all_technicians())


@bp.route("/units")
def units():
    return jsonify(queries.all_units())


@bp.route("/diagnoses")
def diagnoses():
    return jsonify(queries.all_diagnoses())


@bp.route("/diagnoses/<code>")
def diagnosis(code):
    entry = queries.load_diagnosis(code)
    entry.update(queries.chart_numbers(entry["results"]))
    if not names_allowed():  # a visitor gets the numbers of the charts, no persons
        entry["patients"] = []
        entry["results"] = []
    return jsonify(entry)


@bp.route("/patients")
@login_required
def patients():
    return jsonify(queries.all_patients())


@bp.route("/patients/<int:patient_id>")
@login_required
def patient(patient_id):
    person = queries.load_patient(patient_id)
    person["flags"] = queries.flag_counts(person["results"])
    return jsonify(person)


@bp.route("/patients/<int:patient_id>/analyses/<code>")
@login_required
def patient_analysis(patient_id, code):
    # all values of one analysis of one patient, oldest first
    rows = queries.patient_values(patient_id, code)
    if not rows:
        abort(404, f"Patient {patient_id} has no validated result of the analysis {code}.")
    first = rows[0]
    return jsonify({"patient_id": patient_id,
                    "analysis": {"code": code, "name": first["analysis_name"], "unit": first["unit"],
                                 "sample_type": first["sample_type"], "loinc_num": first["loinc_num"]},
                    "values": queries.chart_values(rows)})


@bp.route("/analyses/<code>")
def analysis(code):
    entry = queries.load_analysis(code)
    entry["flags"] = queries.flag_counts(entry["results"])
    entry["values"] = queries.chart_values(entry["results"])
    if not names_allowed():  # a visitor gets the values, but not whose they are
        entry["results"] = []
        for value in entry["values"]:
            value["patient"] = value["patient_id"] = value["technician"] = value["comment"] = None
    return jsonify(entry)
