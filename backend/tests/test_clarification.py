"""Clarification evaluation: for instructions with missing information, the
engine asks exactly the questions a careful person would, and none it can
answer itself (e.g. the data file when only one fits)."""
import pytest

# (instruction, question ids that must be asked), judged against the demo workspace. Three
# first guesses were wrong and were corrected after checking the files (see the notes below).
CASES = [
    ("Follow up with new leads", {"trigger"}),
    ("Every Monday follow up with new leads", set()),
    ("Help me with my work please", {"purpose"}),
    ("Every week send follow-ups to my leads", {"trigger_day"}),
    ("Draft interview invitations for shortlisted candidates", {"trigger"}),
    ("Remind clients with overdue invoices every weekday at 10am", set()),
    # two files match "sales spreadsheet" (sales_leads.csv, sales_pipeline_q3.xlsx): ask which first
    ("Every Friday at 5pm, summarize my sales spreadsheet and email the report", {"source_file"}),
    # no customer list in the demo workspace, so it must ask which file holds the customers
    ("Send a thank you note to customers every Friday", {"source_file"}),
    # a named file leaves only the recipient open
    ("Every Friday at 5pm, summarize sales_leads.csv and email the report", {"report_to"}),
]


@pytest.mark.parametrize("text,expected", CASES)
def test_engine_asks_only_what_is_missing(client, auth, text, expected):
    a = client.post("/api/studio", headers=auth, json={"prompt": text}).json()
    asked = {q["id"] for q in a["questions"]}
    assert asked == expected, f"{text!r}: asked {sorted(asked)}, expected {sorted(expected)}"


def test_report_asks_for_the_recipient_once_the_file_is_chosen(client, auth):
    """Questions come one step at a time; 'to my manager' still needs the manager's address."""
    sales = next(f for f in client.get("/api/files", headers=auth).json() if f["name"] == "sales_leads.csv")
    for text, wording in (("Every Friday at 5pm, summarize my sales spreadsheet and email the report", "Who should receive"),
                          ("Every Friday at 5pm, summarize my sales spreadsheet and email the report to my manager", "manager")):
        a = client.post("/api/studio", headers=auth, json={"prompt": text}).json()
        r = client.post(f"/api/studio/{a['id']}/answer", headers=auth, json={"answers": {"source_file": sales["id"]}}).json()
        assert [q["id"] for q in r["questions"]] == ["report_to"]
        assert wording in r["questions"][0]["prompt"]
        done = client.post(f"/api/studio/{a['id']}/answer", headers=auth, json={"answers": {"report_to": "ravi@brightpath.example"}}).json()
        assert done["questions"] == [] and done["status"] == "ready"
