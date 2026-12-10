# tests of the website. They only read the database:  python3 -m unittest discover -s tests -v
import unittest
from collections import Counter
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest.mock import patch

import app as lims
import pages
import queries

app = lims.create_app()


def client_as(role):
    # a test client that is logged in with this role
    client = app.test_client()
    if role:
        with client.session_transaction() as session:
            session["user"] = {"username": "test", "name": "Test user", "role": role}
    return client


class ReportLogicTests(unittest.TestCase):
    def test_failed_export_preserves_the_previous_dump(self):
        with TemporaryDirectory() as temp:
            target = Path(temp) / "lims_dump.sql"
            target.write_text("previous dump")

            def fail(command, **kwargs):
                output = next(arg.split("=", 1)[1] for arg in command if arg.startswith("--result-file="))
                Path(output).write_text("incomplete dump")
                return CompletedProcess(command, 1, stderr="connection lost")

            with patch.object(lims, "DUMP_FILE", target), patch("shutil.which", return_value="mysqldump"), \
                    patch("subprocess.run", side_effect=fail), self.assertRaisesRegex(SystemExit, "connection lost"):
                lims.dump()
            self.assertEqual("previous dump", target.read_text())

    def test_when_the_lab_supports_a_diagnosis(self):
        self.assertTrue(queries.lab_supports("E11", 5, 2))  # a result outside the range
        self.assertFalse(queries.lab_supports("E11", 5, 0))  # all normal: the diagnosis may be wrong
        self.assertTrue(queries.lab_supports("Z00", 5, 0))  # check-up: normal values are the expected ones
        self.assertFalse(queries.lab_supports("Z00", 5, 1))
        self.assertIsNone(queries.lab_supports("E11", 0, 0))  # no validated result: no answer

    def test_only_finite_measurements_are_plotted(self):
        for text in ("<3", None, "NaN", "Infinity", "1e999"):
            self.assertIsNone(queries.to_number(text))
        self.assertEqual(0, queries.to_number("0"))

    def test_repeated_measurements_share_an_order_column(self):
        common = dict(analysis_code="GLU", analysis_name="Glucose", unit="mmol/L",
                      section="Chemistry", order_id=4)
        first = dict(common, result_id=1, flag="H")
        second = dict(common, result_id=2, flag="N")
        columns, sections = queries.cumulative_report({"orders": [{"order_id": 4}], "results": [first, second]})
        line, = sections["Chemistry"]
        self.assertEqual([{"order_id": 4}], columns)
        self.assertEqual([first, second], line["cells"][4])
        self.assertEqual(2, line["count"])
        self.assertTrue(line["outside"])

    def test_two_diagnoses_contribute_to_their_own_groups(self):
        raw = dict(diagnoses='[{"icd10_code":"Z00","diagnosis":"Check-up"},{"icd10_code":"E11","diagnosis":"Diabetes"}]',
                   patient_id=9, analysis_code="GLU", flag="H")
        with patch.object(queries, "query", return_value=[raw]):
            rows = queries.report_rows("SELECT ...")
        self.assertEqual("E11", rows[0]["icd10_code"])
        self.assertEqual(1, queries.summary(rows)["results"])
        self.assertEqual({"E11": 1, "Z00": 1}, {d["code"]: d["H"] for d in queries.per_diagnosis(rows)})

    def test_invalid_filters_return_errors_before_querying(self):
        client = client_as("staff")
        for params in ("start=2026-02-30", "start=2026-10-05&end=2026-10-01", "doctor=abc"):
            response = client.get("/api/search?" + params)
            self.assertEqual(400, response.status_code)
            self.assertIn("error", response.get_json())
            self.assertEqual(400, client.get("/search?" + params).status_code)


@unittest.skipUnless(lims.CREDENTIALS.is_file(), "set up the read-only MySQL login for integration checks")
class DatabaseReportTests(unittest.TestCase):
    def setUp(self):
        self.client = client_as("staff")

    def json(self, path):
        response = self.client.get(path)
        self.assertEqual(200, response.status_code, response.get_data(as_text=True)[:300])
        return response.get_json()

    def test_totals_match_across_reports(self):
        search = self.json("/api/search")
        self.assertEqual([], search["results"])
        self.assertEqual([], self.json("/api/search?field=patient")["results"])
        with app.test_request_context():
            rows = queries.find_results()
        expected = self.json("/api/statistics")["validated_results"]
        self.assertEqual(expected, len(rows))
        self.assertEqual(expected, len({r["result_id"] for r in rows}))
        self.assertEqual(expected, search["summary"]["results"])
        patients = Counter(r["patient_id"] for r in rows)
        for patient in self.json("/api/patients"):
            self.assertEqual(patient["results"], patients[patient["patient_id"]])
        diagnoses = Counter(d["icd10_code"] for r in rows for d in r["diagnoses"])
        for diagnosis in self.json("/api/diagnoses"):
            self.assertEqual(diagnosis["results"], diagnoses[diagnosis["icd10_code"]])
        self.assertEqual(expected, sum(d["results"] for d in self.json("/api/doctors")))
        self.assertEqual(expected, sum(t["validated"] for t in self.json("/api/technicians")))

    def test_dates_in_the_json_are_plain_text(self):
        # 2026-08-04 09:15 and not "Tue, 04 Aug 2026 09:15:00 GMT"
        self.assertRegex(self.json("/api/statistics")["first_order"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")

    def test_diagnosis_drilldown_and_staff_refinement(self):
        with app.test_request_context():
            rows = queries.find_results()
        row = next(r for r in rows if r["diagnoses"])
        code = row["diagnoses"][0]["icd10_code"]
        exact = self.json("/api/search?diagnosis=" + code)
        detail = self.json("/api/diagnoses/" + code)
        self.assertEqual({r["result_id"] for r in exact["results"]}, {r["result_id"] for r in detail["results"]})
        self.assertEqual(exact["summary"], detail["summary"])
        doctor = row["doctor_id"]
        selected = self.json(f"/api/search?doctor={doctor}&flag=abnormal")
        self.assertEqual({r["result_id"] for r in rows if r["doctor_id"] == doctor and r["flag"] in ("H", "L")},
                         {r["result_id"] for r in selected["results"]})
        page = self.client.get(f"/search?doctor={doctor}").get_data(as_text=True)
        self.assertIn(f'name="doctor" value="{doctor}"', page)

    def test_pending_orders_show_the_ordered_test_count(self):
        with app.test_request_context():
            pending = queries.query("""
                SELECT o.patient_id, (SELECT COUNT(*) FROM order_items oi WHERE oi.order_id = o.order_id) AS tests
                FROM lab_orders o WHERE NOT EXISTS (
                  SELECT 1 FROM order_items oi JOIN measurements m USING (order_item_id)
                  JOIN results r USING (measurement_id)
                  WHERE oi.order_id = o.order_id AND r.validation_status = 'Validated')""")
        for order in pending:
            page = self.client.get(f'/patient/{order["patient_id"]}?view=orders').get_data(as_text=True)
            self.assertRegex(page, rf'No validated result yet \({order["tests"]} analys(?:is|es) ordered\)')
            self.assertNotIn("built-in method", page)

    def test_staff_timing_uses_only_validated_results(self):
        with app.test_request_context():
            technicians = queries.all_technicians()
            rows = queries.query("""SELECT r.technician_id, r.validation_time, m.measurement_time
                                 FROM results r JOIN measurements m USING (measurement_id)
                                 WHERE r.validation_status = 'Validated'""")
        for technician in technicians:
            reviews = [r for r in rows if r["technician_id"] == technician["technician_id"] and r["validation_time"]]
            seconds = [(r["validation_time"] - r["measurement_time"]).total_seconds()
                       for r in reviews if r["measurement_time"]]
            self.assertEqual(max((r["validation_time"] for r in reviews), default=None), technician["last_validation"])
            if seconds:
                self.assertAlmostEqual(sum(seconds) / (60 * len(seconds)), technician["minutes"], delta=0.5)
            else:
                self.assertIsNone(technician["minutes"])


@unittest.skipUnless(lims.CREDENTIALS.is_file(), "set up the read-only MySQL login for integration checks")
class LoginTests(unittest.TestCase):
    def test_visitor_sees_statistics_but_no_names(self):
        visitor = client_as(None)
        staff = client_as("staff")
        # every name of a patient, a doctor and a technician in the database
        names = {p["first_name"] + " " + p["last_name"] for p in staff.get("/api/patients").get_json()}
        names |= {p["last_name"] + ", " + p["first_name"] for p in staff.get("/api/patients").get_json()}
        names |= {person["name"] for path in ("/api/doctors", "/api/technicians") for person in staff.get(path).get_json()}

        # open for everybody: the statistics of a search without persons, of a diagnosis and of an analysis
        for path in ("/", "/?view=activity", "/search", "/search/glucose?field=analysis", "/search/E11?field=diagnosis",
                     "/search?start=2026-10-01&end=2026-10-07", "/diagnosis/E11", "/analysis/GLU",
                     "/api/statistics", "/api/search/glucose?field=analysis", "/api/diagnoses/E11",
                     "/api/analyses/GLU", "/api/suggest/gl", "/api/suggest/ke"):
            response = visitor.get(path)
            self.assertEqual(200, response.status_code, path)
            text = response.get_data(as_text=True)
            found = [name for name in names if name in text]
            self.assertEqual([], found, path)
            self.assertNotIn('href="/patient/', text, path)

        # the numbers of the charts are there, the single results are not
        data = visitor.get("/api/search/glucose?field=analysis").get_json()
        self.assertGreater(data["summary"]["results"], 0)
        self.assertEqual([], data["results"])
        values = visitor.get("/api/analyses/GLU").get_json()["values"]
        self.assertTrue(values)
        self.assertTrue(all(value["patient"] is None and value["patient_id"] is None for value in values))
        self.assertEqual([], visitor.get("/api/diagnoses/E11").get_json()["patients"])

    def test_visitor_cannot_search_for_a_person(self):
        visitor = client_as(None)
        for path in ("/patient/9", "/staff", "/search/Keller?field=patient", "/search/Kessler?field=doctor",
                     "/search/Berisha?field=technician", "/search/Keller", "/search?doctor=3", "/search?technician=2"):
            response = visitor.get(path)
            self.assertEqual(302, response.status_code, path)
            self.assertIn("/login", response.headers["Location"])
        for path in ("/api/patients", "/api/patients/9", "/api/patients/9/analyses/GLU", "/api/doctors",
                     "/api/technicians", "/api/search/Keller?field=patient", "/api/search/Keller", "/api/search?doctor=3"):
            self.assertEqual(401, visitor.get(path).status_code, path)

    def test_unsupported_diagnoses_are_counted_the_same_everywhere(self):
        staff = client_as("staff")
        for diagnosis in client_as(None).get("/api/diagnoses").get_json():
            code = diagnosis["icd10_code"]
            self.assertLessEqual(diagnosis["supported"] + diagnosis["not_supported"], diagnosis["patients"], code)
            detail = staff.get("/api/diagnoses/" + code).get_json()
            answers = [person["supported"] for person in detail["patients"]]
            self.assertEqual(diagnosis["supported"], answers.count(True), code)
            self.assertEqual(diagnosis["not_supported"], answers.count(False), code)
            self.assertEqual(detail["support"]["not_supported"], answers.count(False), code)

    def test_dropdown_lists_of_the_search_field(self):
        visitor, staff = client_as(None), client_as("staff")
        analyses = visitor.get("/api/options/analysis").get_json()
        self.assertIn({"type": "Analysis", "text": "Glucose (GLU)", "id": "GLU", "url": "/analysis/GLU"}, analyses)
        self.assertEqual(sorted(a["text"].lower() for a in analyses), [a["text"].lower() for a in analyses])
        for field in ("diagnosis", "department", "loinc"):
            self.assertTrue(visitor.get("/api/options/" + field).get_json(), field)
        for field in ("patient", "doctor", "technician"):  # lists with names need a login
            self.assertEqual(401, visitor.get("/api/options/" + field).status_code, field)
            self.assertTrue(staff.get("/api/options/" + field).get_json(), field)
        self.assertEqual(404, staff.get("/api/options/nothing").status_code)

    def test_only_the_admin_sees_the_box_behind_the_page(self):
        self.assertNotIn("Behind this page", client_as(None).get("/").get_data(as_text=True))
        self.assertNotIn("Behind this page", client_as("staff").get("/patient/9").get_data(as_text=True))
        self.assertIn("Behind this page", client_as("admin").get("/patient/9").get_data(as_text=True))

    def test_wrong_password_does_not_log_in(self):
        visitor = client_as(None)
        response = visitor.post("/login", data={"username": "noor", "password": "not the password"})
        self.assertEqual(200, response.status_code)
        self.assertIn("not right", response.get_data(as_text=True))
        self.assertEqual(302, visitor.get("/staff").status_code)

    def test_the_login_of_the_seed_accounts_works(self):
        import add_data
        if not add_data.DEMO_PASSWORDS.is_file():
            self.skipTest("the demo passwords are not in git (instance/demo_users.cnf)")
        for username, full_name, role in add_data.APP_USERS:
            password = add_data.demo_password(username)
            visitor = client_as(None)
            response = visitor.post("/login", data={"username": username, "password": password, "next": "/staff"})
            self.assertEqual(302, response.status_code, username)
            self.assertTrue(response.headers["Location"].endswith("/staff"))
            self.assertEqual(200, visitor.get("/staff").status_code)
            # the API accepts the same account with every request (curl -u name)
            api = client_as(None).get("/api/patients/9", auth=(username, password))
            self.assertEqual(200, api.status_code)

    def test_help_about_and_contact_are_open_for_everybody(self):
        visitor = client_as(None)
        for path in ("/help", "/about", "/contact"):
            self.assertEqual(200, visitor.get(path).status_code, path)
        # the contact page says how to reach the author: by e-mail and on GitHub
        contact = visitor.get("/contact").get_data(as_text=True)
        self.assertIn("mailto:" + pages.CONTACT_EMAIL, contact)
        self.assertIn(pages.GITHUB_URL + "/issues", contact)


if __name__ == "__main__":
    unittest.main()
