"""CSV analysis agents: the result is a CSV preview, related files are recommended,
and the search prompt is editable. Read-only: nothing is ever sent."""
import csv
import io

PROMPT = "Analyse my sales leads CSV and show me the results, then recommend related files."


def _build(client, auth, prompt=PROMPT):
    r = client.post("/api/studio", headers=auth, json={"prompt": prompt})
    assert r.status_code == 200, r.text
    return r.json()


def _test_run(client, auth, agent_id):
    r = client.post(f"/api/agents/{agent_id}/runs", headers=auth, json={"mode": "test"})
    assert r.status_code == 200, r.text
    return client.get(f"/api/runs/{r.json()['id']}", headers=auth).json()


def _log(run, tool):
    return next(l for l in run["logs"] if l["tool"] == tool)


def test_analysis_is_understood_and_planned_without_email_or_approval(client, auth):
    a = _build(client, auth)
    req = a["requirement"]
    assert req["purpose"] == "analysis" and req["pattern"] == "analysis"
    assert req["source"]["file_name"] == "sales_leads.csv"
    assert req["approval"]["required"] is False
    assert a["questions"] == [] and a["status"] == "ready"
    tools = [s["tool"] for s in a["workflow"]["steps"]]
    assert tools == ["spreadsheet.read", "data.analyze", "search.recommend", "notify.summary"]
    assert not {"email.send", "approval.request", "ai.draft", "memory.record"} & set(tools)
    v = a["workflow"]["validation"]
    assert v["valid"] and v["status"] == "pass"
    assert any(c["id"] == "result" and c["status"] == "pass" for c in v["checks"])
    # Jerry writes the search prompt; it is exposed for editing
    sp = a["search_prompt"]
    assert sp["suggested"] and sp["current"] == sp["suggested"] and sp["edited"] is False
    assert "Status" in sp["suggested"]


def test_emailing_requests_are_not_mistaken_for_analysis(client, auth):
    for text, purpose in [("Every Friday at 5pm, summarize the sales pipeline and email it to my manager.", "report"),
                          ("Analyse my leads and email the summary to my manager", "report"),
                          ("Every Monday, read my sales spreadsheet, identify new leads and draft follow-up emails for approval.", "follow_up")]:
        a = client.post("/api/studio", headers=auth, json={"prompt": text}).json()
        assert a["requirement"]["purpose"] == purpose, text


def test_test_run_shows_csv_preview_and_sends_nothing(client, auth):
    a = _build(client, auth)
    outbox_before = len(client.get("/api/outbox", headers=auth).json())
    run = _test_run(client, auth, a["id"])
    assert run["status"] == "completed", run
    assert all(l["status"] == "passed" for l in run["logs"])
    assert run["approval_id"] is None
    assert "Nothing was sent" in run["summary"]["headline"]
    assert run["summary"]["analysed"] == 20 and run["summary"]["recommended"] >= 1
    tables = _log(run, "data.analyze")["output"]["tables"]
    assert [t["title"] for t in tables] == ["Breakdown by Status", "Column profile"]
    breakdown = {r["Status"]: r for r in tables[0]["rows"]}
    assert breakdown["New"]["Rows"] == "15" and breakdown["Contacted"]["Rows"] == "5"
    assert breakdown["New"]["Share"] == "75%" and "Total Deal Value" in tables[0]["columns"]
    profile = {r["Column"]: r for r in tables[1]["rows"]}
    assert profile["Email"]["Type"] == "email" and profile["Email"]["Filled"] == "20" and profile["Email"]["Unique"] == "20"
    assert profile["Deal Value"]["Type"] == "number" and profile["Deal Value"]["Min"] != ""
    assert len(client.get("/api/outbox", headers=auth).json()) == outbox_before


def test_recommendations_are_other_files_ranked_with_reasons(client, auth):
    a = _build(client, auth)
    run = _test_run(client, auth, a["id"])
    rec = _log(run, "search.recommend")["output"]
    names = [f["name"] for f in rec["results"]]
    assert names and "sales_leads.csv" not in names
    assert names[0] == "sales_pipeline_q3.xlsx"  # shares Company / Owner / Deal Value with the leads
    scores = [f["score"] for f in rec["results"]]
    assert scores == sorted(scores, reverse=True) and all(0 < s <= 100 for s in scores)
    assert all(f["reasons"] and f["columns"] and f["sample"] for f in rec["results"])
    files = {f["id"] for f in client.get("/api/files", headers=auth).json()}
    assert all(f["id"] in files for f in rec["results"])  # only this workspace's files
    assert rec["scanned"] == len(files) - 1
    assert rec["edited"] is False and rec["prompt"] == rec["suggested_prompt"]


def test_search_prompt_can_be_edited_searched_saved_and_reset(client, auth):
    a = _build(client, auth)
    aid = a["id"]
    suggested = a["search_prompt"]["suggested"]
    # a more specific prompt re-ranks the files without changing the agent
    r = client.post(f"/api/agents/{aid}/recommend", headers=auth,
                    json={"prompt": "  candidates   interview shortlisted hiring  "})
    assert r.status_code == 200
    body = r.json()
    assert body["prompt"] == "candidates interview shortlisted hiring"  # whitespace tidied
    assert body["results"][0]["name"] == "candidates.csv"
    assert any("Matches your search" in x for x in body["results"][0]["reasons"])
    assert client.get(f"/api/agents/{aid}", headers=auth).json()["search_prompt"]["edited"] is False
    # too short / empty prompts are refused
    for bad in ("  ", "ab"):
        assert client.post(f"/api/agents/{aid}/recommend", headers=auth, json={"prompt": bad}).status_code in (422,)
        assert client.put(f"/api/agents/{aid}/search-prompt", headers=auth, json={"prompt": bad}).status_code == 422
    # saving it makes later runs use it, and does not rebuild the workflow
    version = a["workflow"]["version"]
    saved = client.put(f"/api/agents/{aid}/search-prompt", headers=auth, json={"prompt": "invoices payment due amount"}).json()
    assert saved == {"suggested": suggested, "current": "invoices payment due amount", "edited": True}
    again = client.get(f"/api/agents/{aid}", headers=auth).json()
    assert again["workflow"]["version"] == version and again["search_prompt"]["edited"] is True
    run = _test_run(client, auth, aid)
    rec = _log(run, "search.recommend")["output"]
    assert rec["prompt"] == "invoices payment due amount" and rec["edited"] is True
    assert rec["results"][0]["name"] == "invoices.csv" and rec["suggested_prompt"] == suggested
    # the saved prompt survives a refinement of the agent
    client.post(f"/api/studio/{aid}/refine", headers=auth, json={"text": "run it every Monday at 9am"})
    assert client.get(f"/api/agents/{aid}", headers=auth).json()["search_prompt"]["current"] == "invoices payment due amount"
    # reset goes back to Jerry's suggestion
    reset = client.delete(f"/api/agents/{aid}/search-prompt", headers=auth).json()
    assert reset["edited"] is False and reset["current"] == suggested


def test_search_prompt_is_only_for_analysis_agents_and_this_workspace(client, auth):
    mail = client.post("/api/studio", headers=auth, json={"prompt": "Every Monday, check my sales spreadsheet, identify new leads, generate personalized follow-up emails, and show them to me before sending."}).json()
    assert mail["search_prompt"] is None
    for call in (lambda: client.post(f"/api/agents/{mail['id']}/recommend", headers=auth, json={"prompt": "leads"}),
                 lambda: client.put(f"/api/agents/{mail['id']}/search-prompt", headers=auth, json={"prompt": "leads"}),
                 lambda: client.delete(f"/api/agents/{mail['id']}/search-prompt", headers=auth)):
        assert call().status_code == 409
    assert client.post("/api/agents/agt_missing/recommend", headers=auth, json={"prompt": "leads"}).status_code == 404
    assert client.post(f"/api/agents/{mail['id']}/recommend", json={"prompt": "leads"}).status_code == 401


def test_result_tables_download_as_csv(client, auth):
    a = _build(client, auth)
    run = _test_run(client, auth, a["id"])
    r = client.get(f"/api/runs/{run['id']}/tables/0/download", headers=auth)
    assert r.status_code == 200 and "text/csv" in r.headers["content-type"]
    assert 'filename="breakdown-by-status.csv"' in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert rows[0][:3] == ["Status", "Rows", "Share"] and rows[1][:2] == ["New", "15"]
    prof = list(csv.reader(io.StringIO(client.get(f"/api/runs/{run['id']}/tables/1/download", headers=auth).content.decode("utf-8-sig"))))
    assert prof[0][0] == "Column" and len(prof) == 12  # header + the file's 11 columns
    assert client.get(f"/api/runs/{run['id']}/tables/5/download", headers=auth).status_code == 404
    assert client.get(f"/api/runs/{run['id']}/tables/-1/download", headers=auth).status_code == 404
    assert client.get(f"/api/runs/run_missing/tables/0/download", headers=auth).status_code == 404
    assert client.get(f"/api/runs/{run['id']}/tables/0/download").status_code == 401


def test_live_run_needs_a_test_first_then_completes_without_approval(client, auth):
    a = _build(client, auth)
    assert client.post(f"/api/agents/{a['id']}/runs", headers=auth, json={"mode": "live"}).status_code == 409
    _test_run(client, auth, a["id"])
    r = client.post(f"/api/agents/{a['id']}/runs", headers=auth, json={"mode": "live"})
    assert r.status_code == 200
    run = client.get(f"/api/runs/{r.json()['id']}", headers=auth).json()
    assert run["status"] == "completed" and run["approval_id"] is None
    assert "Test passed" not in run["summary"]["headline"] and run["summary"]["analysed"] == 20
    assert client.get("/api/approvals", headers=auth).json() is not None


def test_analyze_rows_edge_cases():
    from app.runtime.executor import analyze_rows
    empty = analyze_rows(["A", "B"], [], None, None)
    assert [t["title"] for t in empty] == ["Column profile"]
    assert all(r["Filled"] == "0" and r["Type"] == "empty" for r in empty[0]["rows"])
    rows = [{"Team": "x", "Pay": "$1,200"}, {"Team": "y", "Pay": "800"}, {"Team": "x", "Pay": ""}, {"Team": "x", "Pay": "n/a"}]
    t = analyze_rows(["Team", "Pay"], rows, None, "Pay")
    assert t[0]["title"] == "Breakdown by Team"
    assert {r["Team"]: r["Rows"] for r in t[0]["rows"]} == {"x": "3", "y": "1"}
    assert t[0]["rows"][0]["Total Pay"] == "1200"
    only_sum = analyze_rows(["Pay"], [{"Pay": "5"}, {"Pay": "7"}], None, "Pay")
    assert only_sum[0]["title"] == "Totals" and only_sum[0]["rows"][0]["Total Pay"] == "12"
    many = [{"K": str(i), "V": "1"} for i in range(500)]
    big = analyze_rows(["K", "V"], many, "K", None)
    assert len(big[0]["rows"]) == 200 and big[0]["total_rows"] == 500


def test_recommend_helpers():
    from app.runtime import recommend
    assert recommend.tokens("Statuses of the sales leads, status") >= {"status", "sale", "lead"}
    assert "the" not in recommend.tokens("the status") and "files" not in recommend.tokens("find files")
    p = recommend.suggest_prompt("sales_leads.csv", ["Name", "Email", "Status"], {"status": "Status"}, {"plural": "leads"})
    assert p.startswith("Files related to sales leads") and "Focus on Status" in p and len(p) <= 300
    assert recommend.clean_prompt("  a \n  b  ") == "a b" and len(recommend.clean_prompt("x" * 900)) == 300


def test_downloaded_result_cannot_carry_spreadsheet_formulas(client, auth):
    raw = b"Zed,Zork\n=HYPERLINK(\"http://evil.example\"),a\n=HYPERLINK(\"http://evil.example\"),b\nplain,c\n"
    up = client.post("/api/files", headers=auth, files={"file": ("formula_demo.csv", raw, "text/csv")})
    assert up.status_code == 200, up.text
    fid = up.json()["id"]
    a = _build(client, auth, "Analyse my formula_demo.csv and show me the results.")
    assert a["requirement"]["source"]["file_id"] == fid, a["requirement"]["source"]
    run = _test_run(client, auth, a["id"])
    prof = [t for t in _log(run, "data.analyze")["output"]["tables"] if t["title"] == "Column profile"][0]
    assert {r["Column"] for r in prof["rows"]} == {"Zed", "Zork"}
    body = client.get(f"/api/runs/{run['id']}/tables/{len(_log(run, 'data.analyze')['output']['tables']) - 1}/download", headers=auth).content.decode("utf-8-sig")
    cells = [c for row in csv.reader(io.StringIO(body)) for c in row]
    assert not any(c.startswith("=") for c in cells)
    assert any(c.startswith("'=HYPERLINK") for c in cells)
    assert client.delete(f"/api/agents/{a['id']}", headers=auth).status_code == 200
    assert client.delete(f"/api/files/{fid}", headers=auth).status_code == 200
