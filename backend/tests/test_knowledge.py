"""Knowledge ingestion: Word documents, and PDF citations with page numbers."""
import io


def _docx_bytes() -> bytes:
    from docx import Document
    doc = Document()
    doc.add_heading("Zephyrine Onboarding", level=1)
    doc.add_paragraph("Every Zephyrine customer gets a dedicated onboarding manager for the first 30 days.")
    doc.add_heading("Zephyrine Support Hours", level=1)
    doc.add_paragraph("Support is open Monday to Saturday, 9am to 7pm IST.")
    t = doc.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Plan", "Price"
    t.cell(1, 0).text, t.cell(1, 1).text = "Zephyrine Team", "Rs 4,999 per month"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _pdf_bytes() -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 760, "Quillmark Refunds")
    c.drawString(72, 740, "Quillmark refunds are processed within seven working days of the request.")
    c.showPage()
    c.drawString(72, 760, "Annual Quillmark plans can be cancelled for a prorated refund at any time.")
    c.showPage()
    c.save()
    return buf.getvalue()


def test_docx_ingest_keeps_headings_and_tables(client, auth):
    r = client.post("/api/knowledge", headers=auth, files={"file": ("zephyrine.docx", io.BytesIO(_docx_bytes()),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
    assert r.status_code == 200, r.text
    kid = r.json()["id"]
    try:
        doc = client.get(f"/api/knowledge/{kid}", headers=auth).json()
        sections = {c["section"] for c in doc["chunks"]}
        assert {"Zephyrine Onboarding", "Zephyrine Support Hours"} <= sections
        hits = client.post("/api/knowledge/search", headers=auth, json={"query": "zephyrine team plan price"}).json()
        assert hits and "4,999" in hits[0]["text"]
    finally:
        client.delete(f"/api/knowledge/{kid}", headers=auth)


def test_pdf_citations_carry_page_numbers(client, auth):
    r = client.post("/api/knowledge", headers=auth, files={"file": ("quillmark.pdf", io.BytesIO(_pdf_bytes()), "application/pdf")})
    assert r.status_code == 200, r.text
    kid = r.json()["id"]
    try:
        hits = client.post("/api/knowledge/search", headers=auth, json={"query": "quillmark annual plan cancelled prorated"}).json()
        assert hits[0]["section"] == "Quillmark Refunds · p. 2"  # heading carried over the page break
        hits = client.post("/api/knowledge/search", headers=auth, json={"query": "quillmark refunds seven working days"}).json()
        assert hits[0]["section"] == "Quillmark Refunds · p. 1"
    finally:
        client.delete(f"/api/knowledge/{kid}", headers=auth)
