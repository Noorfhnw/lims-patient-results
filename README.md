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
