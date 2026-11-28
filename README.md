# LIMS Patient Results

This is my final assignment for the lecture "Flask": a web-based user interface for my database
`Laboratory_Information_Management_System` (the LIMS from the exercises of the semester).

My idea: the website shows the validated laboratory results of the patients. A user searches for a
patient, a diagnosis or an analysis and gets the results as a table with charts. Every analysis links to its
entry in LOINC, UniProt or ChEBI.

## Plan

- Flask backend that reads the database with a read-only MySQL user
- Home page: title, short text about the database, numbers of the database entries, search field with Go button
- Result page: table with the search hits, charts (pie and bar chart), links to LOINC
- More pages: one diagnosis, one patient, one analysis
- Help, about and contact page
- REST API: the results also as JSON under `/api/...`
- Dump of the database for the hand-in

## Requirements

Python 3, MySQL 8 and the packages in `requirements.txt`:

```bash
pip install -r requirements.txt
```

## Database

The database `Laboratory_Information_Management_System` (MySQL 8) follows a lab order from the request of
the doctor to the validated result: patients, lab orders, order items, samples, measurements and results,
with reference data from LOINC, UniProt and ChEBI.

The website needs a diagnosis for every order, and more patients than the database had. `add_data.py`
adds them: the tables `diagnoses` (ICD-10) and `order_diagnoses`, a diagnosis for the old orders and
40 new test patients with lab orders and results. All patients are invented. The script connects as
MySQL root and stops if the diagnoses are already there.

```bash
python3 add_data.py
```

`lims_dump.sql` is the dump of the database with these data (written with `mysqldump`). Load it on
another computer with:

```bash
mysql -u root < lims_dump.sql
```

## Run the website

The backend is `app.py` (Flask). It reads the database with the read-only user `report_user`.
Create this user once, as MySQL root:

```bash
python3 app.py --setup
```

Then start the website and open <http://127.0.0.1:5002>:

```bash
python3 app.py
```

`python3 app.py --dump` writes `lims_dump.sql` again.

So far: the home page, the search with the result page, the pages of a diagnosis, a patient and an
analysis, the REST API and the charts. The charts (Google Charts) load their numbers from the API.
Still to do: help, about and contact page.
