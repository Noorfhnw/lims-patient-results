# LIMS Patient Results

This is my final assignment for the lecture "Flask": a web-based user interface for my database
`Laboratory_Information_Management_System`. My website presents the **validated laboratory results of the patients**.
A user searches for a patient, a diagnosis, an analysis, a doctor or a technician, also in a chosen period,
and gets the results as a table with five charts. From there the user opens the cumulative report of a patient
(I built it like the lab view of a hospital information system), sees which doctor ordered how many tests and
which technician validated the results, and follows every analysis to its entry in LOINC, UniProt or ChEBI and
every diagnosis to its entry in ICD-10.

## The assignment and how I solved it

| Requirement of the assignment slide | My solution | Where |
|---|---|---|
| Flask | My whole backend is one Flask application, built by `create_app()`. The pages, the login and the API are three blueprints. Flask-MySQL connects it to the database: `cur = mysql.get_db().cursor()` | `app.py`, `pages.py`, `auth.py`, `api.py`, `queries.py` |
| Home page: title | "Laboratory workspace" | `/` |
| Home page: purpose/about text | A paragraph under the title says what the database is, what it stores and where the reference data comes from, with a link to the long text on the about page | `/`, `/about` |
| Home page: statistics of database entries | The number of entries of the reference databases (ICD-10, LOINC, UniProt, ChEBI), the patients and results of every diagnosis, and beside the table a pie chart with the share of every diagnosis in all results. The analysis catalogue has a pie chart of the analyses per specimen. Result statistics has the charts by department and by week. | `/`, `/?view=activity` |
| Home page: search field with Go button **or** table with links | I did both: a search field with Go button. A list before the field says what is searched (patient, doctor, technician, analysis, diagnosis, department, LOINC number). The search field itself is a dropdown list of all entries of this field, and typing makes the list shorter. A table of all diagnoses and a list of all analyses with links. Patients are not listed: they are shown after a search | `/` |
| Result page: what was found | A table "Found" names first what the term is (patient, doctor, analysis ...), each with the link to its page | `/search/<term>` |
| Result page: result table with search hits | Table with date, patient, analysis, result, flag, diagnosis, doctor who ordered, technician who validated, LOINC | `/search/<term>` |
| Result page: graphics showing result statistics | Charts: reference range (pie), hits per analysis and per diagnosis (bars), patients by age and by sex (pies), hits per week (line with the peaks) | `/search/<term>` |
| Extra: wrong diagnoses | I added a chart and a table column that count, per diagnosis, the patients whose lab values do not support the diagnosis (all results inside the range). The page of a diagnosis says it for every patient. The rule is the function `lab_supports()` in `queries.py` | `/`, `/diagnosis/<code>` |
| Result page: link out to external database entries | Every LOINC number opens the entry at loinc.org | `/search/<term>` |
| Bonus 1 (+0.5): consecutive result pages and help/about/contact pages | Home -> diagnosis -> patient -> analysis. The "?" menu in the header and the footer of every page link to help, about and contact | `/diagnosis/<code>`, `/patient/<id>`, `/analysis/<code>`, `/help`, `/about`, `/contact` |
| Bonus 2 (+0.5): RESTful API, result page callable directly via URL | Every result page has its own address, and every page has a JSON twin | `/search/glucose`, `/api/search/glucose` |

## Login and roles

| Who | Sees |
|---|---|
| Visitor without a login | Statistics only, never a name: the home page, the search in the fields without persons (analysis, diagnosis, department, LOINC number, period) with its five charts, the numbers and charts of a diagnosis and of an analysis, help, about, contact |
| `staff` | Also the names: the single results, the patients of a diagnosis, the patient records, the search for a patient, a doctor or a technician, and the staff page |
| `admin` | The same as `staff`, and the box "Behind this page" with the SQL queries of the backend and the API calls of the frontend |

I keep the accounts in the table `app_users`. The database stores only the hash of a password
(`werkzeug.security`), and Flask keeps the login in a signed cookie (`session`). In `pages.py` and `api.py` I gave the pages that
are only for users the decorator `@login_required`, and the pages that are open as statistics ask
`names_allowed()` before they show a name.

| Account | Role | For |
|---|---|---|
| `noor` | `staff` | Staff of the laboratory |
| `abdullah` | `admin` | My teacher |

I did not put the two demo passwords into git. `add_data.py` reads them from the file `instance/demo_users.cnf`
(section `[demo_users]`, one line `name = password` per account). I send them together with my hand-in.

A program that calls the API sends the name of an account with every request, and curl asks for the password:

```bash
curl -u noor http://127.0.0.1:5002/api/patients/9
```

Without an account the API gives the same statistics as the pages: the numbers of the charts, but no
names and no single results. Addresses that return persons (`/api/patients/...`, `/api/doctors`,
`/api/technicians`, a search for a patient) answer with status 401.

## Learning goals of the lecture

| Learning goal of the lecture | How my project shows it |
|---|---|
| Understand how websites communicate with databases | Browser -> Flask -> MySQL and back. The box "Behind this page" at the end of every page shows the SQL queries of this page and the API calls of the JavaScript |
| Access my MySQL database via a web browser | The pages at `http://127.0.0.1:5002` are filled from MySQL at every request |
| Search my MySQL database and report the result on the web browser | The search field sends the term to Flask, Flask runs a `SELECT ... LIKE`, the result page shows the hits |
| Allow access to my database to third parties via APIs | REST API under `/api/...` that returns JSON, for `curl` or another program. The charts of the website use the same API |

## How to run

```bash
python3 -m pip install -r requirements.txt
```

Load the dump into MySQL (version 8 or newer). It creates the database `Laboratory_Information_Management_System`
with all tables. If root has a password, add `-p`.

```bash
mysql -u root < lims_dump.sql
```

Create the read-only user of the web app (only the first time, as MySQL root, before the website is started):

```bash
flask --app app setup
```

Start the website:

```bash
python3 app.py
```

Then open <http://127.0.0.1:5002> in the browser. Stop the server with `Ctrl+C`.

I wrote tests that only read the database and check that the search, the patient pages, the diagnoses and
the staff page give the same totals. Run them after the setup:

```bash
python3 -m unittest discover -s tests -v
```

## Files

| Path | Layer | What it is |
|---|---|---|
| `app.py` | Backend | `create_app()`: settings, database connection, blueprints, error pages. Also the commands `setup` and `dump` |
| `pages.py` | Backend | The pages of the website (blueprint `pages`) and the date formats for the templates |
| `queries.py` | Backend | Database access with Flask-MySQL (`query()`), all SQL queries of the website and the numbers for the charts |
| `auth.py` | Backend | Login and roles (blueprint `auth`): the login page, `current_user()`, `names_allowed()`, the decorator `@login_required` |
| `api.py` | Backend | REST API (blueprint `api`): all addresses under `/api` |
| `add_data.py` | Database | My script that adds the diagnoses, more test patients and the table of units to the database (already done, the dump contains them) |
| `templates/base.html` | Frontend | Frame of every page: head, navigation, box "Behind this page", footer |
| `templates/_parts.html` | Frontend | Jinja macros used on several pages: search form, flag, LOINC link, ICD-10 link |
| `templates/home.html` | Frontend | Home page |
| `templates/results.html` | Frontend | Result page of the search |
| `templates/login.html` | Frontend | The login page |
| `templates/diagnosis.html` | Frontend | One diagnosis with its patients |
| `templates/staff.html` | Frontend | Doctors (ordered tests) and technicians (validated results) |
| `templates/patient.html` | Frontend | Cumulative report of one patient with the curve |
| `templates/analysis.html` | Frontend | Details of one analysis |
| `templates/help.html`, `about.html`, `contact.html`, `error.html` | Frontend | Help, about, contact and error page |
| `static/style.css` | Frontend | Colours and boxes (the rest is Bootstrap) |
| `static/charts.js` | Frontend | The charts (Google Charts) and the calls to the API |
| `static/search.js` | Frontend | The suggestions under the search field |
| `static/patient.js` | Frontend | Patient page: the curve shows the analysis chosen in the table, and the filters of the table |
| `lims_dump.sql` | Database | Dump of the database, written by `flask --app app dump` |
| `DB_EER.png` | Database | EER diagram of the database |
| `instance/web_user.cnf`, `instance/demo_users.cnf` | | Login of the web user (written by `flask --app app setup`) and the demo passwords. Private, not on GitHub |

## How it works

```
Browser (frontend)               Flask (backend)                       MySQL (database)
------------------               ---------------                       ----------------
GET /search/glucose  ----------> search("glucose") in pages.py
                                 find_results()  -- SELECT ... -----> LIMS database
                                                 <-- rows -----------
                                 render_template("results.html", rows=...)
                                 Jinja fills the HTML with the rows
<-- finished HTML page ---------

charts.js:
fetch("/api/search/glucose") --> search("glucose") in api.py
                                 find_results()  -- SELECT ... -----> LIMS database
                                                 <-- rows -----------
                                 counts the numbers for the charts
<-- JSON -----------------------
Google Charts draws the five charts
```

1. The browser asks Flask for an address, for example `/search/glucose`.
2. Flask calls the function that belongs to the address (`@bp.route` in `pages.py` or `api.py`). The function runs the SQL query
   with a cursor of Flask-MySQL: `cur = mysql.get_db().cursor()`, `cur.execute(sql, params)`, `cur.fetchall()`.
   This happens in one place, the function `query()` in `queries.py`.
3. Flask gives the rows to a Jinja template. Jinja writes them into the HTML:
   `{{ variable }}` prints a value, `{% for %}` repeats a table row, `{% if %}` decides what is shown.
4. The browser receives the finished HTML page with the table.
5. The JavaScript in `charts.js` asks the REST API for the numbers of the charts (`fetch`), receives JSON
   and draws the charts with Google Charts.

I made the charts **dynamic**: when the user chooses a department (home page), a patient or a period (analysis
page), an analysis (patient page) or another number (staff page), the JavaScript draws the chart again with
the new numbers. The page is not loaded again.

## Pages

| Address | Page |
|---|---|
| `/` | Home: title, about text, statistics, search, table of all diagnoses, list of analyses |
| `/search` | The search page. Nothing is listed before a search |
| `/search/<term>?field=analysis` | The term is searched only in one field: `patient`, `doctor`, `technician`, `analysis`, `diagnosis`, `department` or `loinc`. Without `field`: in all fields |
| `/search/<term>` | Result page for a term: patient name, patient ID, doctor, technician, analysis, diagnosis (name or ICD-10 code), LOINC number or department |
| `/search/<term>?start=2026-10-01&end=2026-10-31` | Only the hits measured in this period |
| `/search?doctor=3`, `/search?technician=2` | Results of the tests one doctor ordered, results one technician validated |
| `/search/<term>?flag=abnormal` | Only the hits outside the reference range |
| `/search/<term>?page=2` | Next page of the hits (25 per page) |
| `/diagnosis/<code>` | One diagnosis: charts, its patients, link to ICD-10 |
| `/patient/<id>` | Cumulative report of one patient, the newest order on the left. A click on an analysis shows its curve, a click on a date shows the order |
| `/patient/29?analysis=MCV` | The same with one analysis already chosen, here MCV |
| `/patient/<id>?view=orders` | The orders of the patient with their results, the sample and who validated them |
| `/analysis/<code>` | One analysis: unit with UCUM code, LOINC codes, protein or compound, charts (also a comparison of the patients over time), all results |
| `/staff` | Search field. Doctors: who ordered how many tests. Technicians: who validated or rejected how many results, and how long a validation takes |
| `/help`, `/about`, `/contact` | Help, about and contact |

The search field sends `/search?q=glucose`. Flask forwards this to the address `/search/glucose`.
I did this so that every result has an address that can be saved or sent.

## REST API

| Address | Returns |
|---|---|
| `GET /api/statistics` | Number of entries in the database |
| `GET /api/search` | The numbers of the charts for all validated results. Without a term or a filter the list of results is empty |
| `GET /api/search?diagnosis=E11`, `GET /api/search?department=Cardiology` | Results of one diagnosis or one department |
| `GET /api/search/<term>` | Search hits with their statistics (the numbers of the five charts) |
| `GET /api/search/<term>?flag=abnormal` | Only the hits outside the reference range |
| `GET /api/search/<term>?start=2026-10-01&end=2026-10-31` | Only the hits of a period. Also `?doctor=3` and `?technician=2` |
| `GET /api/options/<field>` | All entries of one search field (`analysis`, `diagnosis`, `department`, `loinc`; after a login also `patient`, `doctor`, `technician`). The search field shows them as a dropdown list |
| `GET /api/suggest/<letters>` | What starts with these letters: type, name and address. The search field uses it |
| `GET /api/doctors` | All doctors with their patients, orders, ordered tests and validated results |
| `GET /api/technicians` | All technicians with their validated and rejected results |
| `GET /api/units` | The units with name, UCUM code and analyses |
| `GET /api/diagnoses` | All diagnoses with their number of patients, orders and results, and how many patients have lab values that support the diagnosis or not |
| `GET /api/diagnoses/<code>` | One diagnosis with patients, results and statistics |
| `GET /api/patients` | All patients with their number of orders and results |
| `GET /api/patients/<id>` | One patient with orders, diagnoses and results |
| `GET /api/patients/<id>/analyses/<code>` | The values of one analysis of one patient (the curve). 404 if the patient has no result of this analysis |
| `GET /api/analyses/<code>` | One analysis with LOINC codes, molecules and results |

An unknown patient, diagnosis or analysis returns status 404 with `{"error": "..."}`. A wrong date, a start date
after the end date or a wrong doctor or technician ID returns status 400.

Example:

```bash
curl http://127.0.0.1:5002/api/patients/30/analyses/PLT
```

## The data

| Table | Rows | Source |
|---|---|---|
| `patients`, `lab_orders`, `samples`, `measurements`, `results`, ... | 24 patients, 42 orders | ETL exercise (week 7) |
| `loinc_codes`, `uniprot_proteins`, `chebi_compounds` | 35, 13, 5 | Life science databases (week 10) |
| 12 more analyses (lipids, liver, kidney, iron store, thyroid, heart) | 12 analyses, 12 LOINC codes from the LOINC web API, 358 results | `add_data.py` |
| `diagnoses`, `order_diagnoses` | 14 diagnoses, one per order | `add_data.py` |
| red blood count (erythrocytes, hematocrit, MCV, MCH, MCHC) | 5 analyses, 5 LOINC codes, 300 results calculated from the hemoglobin of the same order | `add_data.py` |
| eGFR (kidney function) | 1 analysis with LOINC code, calculated from every creatinine result with the formula CKD-EPI 2021 (creatinine, age, sex) | `add_data.py` |
| 8 inpatients | 8 patients, 112 lab orders (one every morning and every evening for one week), 689 results that go slowly back to normal | `add_data.py` |
| `units` | 17 units with UCUM code, `analyses.unit_id` points to them | `add_data.py` |
| more patients with orders and results | 40 patients, 163 orders, 574 results | `add_data.py` |

With `add_data.py` I gave every lab order a diagnosis (ICD-10) and added patients whose values fit their diagnosis:
a diabetes patient has a high glucose that gets better from order to order. So the curves on the patient page
show a course. I invented all patients, they are test data.

## Database diagram

![EER diagram of the LIMS database](DB_EER.png)

The diagram shows the 19 tables of the laboratory data (the dump has one more, `app_users`, for the
login of the website). The path of a result goes from left to right: a doctor orders analyses for a
patient (`lab_orders`, `order_items`), the samples arrive in the laboratory (`samples`), an instrument measures
them (`measurements`) and a technician validates the result (`results`). The red tables hold the reference data
from LOINC, UniProt and ChEBI.

## Links to external databases

| Database | Link | On page |
|---|---|---|
| LOINC | `https://loinc.org/<loinc_num>` | Result page, patient, analysis |
| UniProt | `https://www.uniprot.org/uniprotkb/<accession>/entry` | Analysis |
| ChEBI | `https://www.ebi.ac.uk/chebi/searchId.do?chebiId=<id>` | Analysis |
| ICD-10 (WHO) | `https://icd.who.int/browse10/2019/en#/<code>` | Diagnosis |

## Security

| Risk | Protection |
|---|---|
| The web app could change or delete data | My web app connects as `report_user` with the role `report_reader`, which has only `SELECT` rights |
| Names of doctors and technicians in the browser | The pages show who ordered and who validated, so `report_reader` can read `doctors` and `technicians`. They are only shown after a login |
| SQL injection through the search field | The search term is passed as a parameter (`%s`) and never pasted into the SQL text |
| Script injection through the search term or text from the database | Jinja escapes every value it prints |
| Passwords in the code | `flask --app app setup` generates the password of the web user and stores it in `instance/web_user.cnf`, next to the demo passwords. I listed the folder `instance/` in `.gitignore` |

## Limits

- I use the Flask development server. For a real website I would put a web server like Apache or Nginx in front.
- Bootstrap and Google Charts are loaded from the internet. Without internet the tables and the search still work,
  and the reference range chart is drawn as simple bars.
- The login protects the pages, but the connection is not encrypted (no HTTPS). This is fine on my own computer (`127.0.0.1`), but not for a public server.
- The box "Behind this page" shows SQL statements. I added it for the demo. It is switched off with `app.config["SHOW_TRACE"] = False` in `create_app()` (`app.py`).
- The flag (normal, high, low) comes from the instrument. The database stores no reference ranges.
- An order can have more than one diagnosis. Its result counts once in the total and once for every diagnosis.
  In the JSON, `diagnoses` has all codes, `icd10_code` and `diagnosis` only the first one (in alphabetical order).
- The unit of an analysis is now in the table `units` (`analyses.unit_id`). I kept the old text column `analyses.unit`, because my first web app (`FullStack`) reads it.
