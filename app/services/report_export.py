"""CSV and PDF files for the reports."""

import csv
import io

from fpdf import FPDF

DANGEROUS_START = ("=", "+", "-", "@")


def _safe(cell):
    """Stop a spreadsheet from running a cell that starts like a formula."""
    text = str(cell)
    return "'" + text if text.startswith(DANGEROUS_START) else text


def _enrollment_lines(report):
    """Return header and rows for the enrollment report."""
    head = ["Student", "Course", "Batch", "Status", "Created"]
    rows = [[r["student"], r["course"], r["batch"], r["status"], r["created_at"]] for r in report["rows"]]
    return head, rows


def _payment_lines(report):
    """Return header and rows for the payment report, refunds as negative amounts."""
    head = ["Type", "Student", "Course", "Batch", "Method", "Amount", "Date"]
    rows = [["payment", r["student"], r["course"], r["batch"], r["method"], r["amount"], r["created_at"]]
            for r in report["payments"]]
    rows += [["refund", r["student"], r["course"], r["batch"], "", -r["amount"], r["created_at"]]
             for r in report["refunds"]]
    return head, rows


def report_lines(kind, report):
    """Return (header, rows) for the chosen report kind."""
    return _payment_lines(report) if kind == "payment" else _enrollment_lines(report)


def report_csv(kind, report):
    """Return the report as CSV text."""
    head, rows = report_lines(kind, report)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(head)
    for row in rows:
        writer.writerow([_safe(cell) for cell in row])
    return buffer.getvalue()


def _summary(kind, report):
    """Return the summary sentence for the top of the PDF."""
    if kind == "payment":
        return (f"Online PKR {report['online_total']}, cash PKR {report['cash_total']}, "
                f"refunds PKR {report['refund_total']}, net PKR {report['net']}")
    counts = report["counts"]
    return f"Pending {counts['pending']}, active {counts['active']}, cancelled {counts['cancelled']}"


def report_pdf(kind, report, title):
    """Return the report as PDF bytes."""
    head, rows = report_lines(kind, report)
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 10, _latin(title), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=9)
    pdf.cell(0, 6, _latin(_summary(kind, report)), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    for line in [head] + rows:
        pdf.cell(0, 5, _latin("  |  ".join(str(cell) for cell in line)), new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def _latin(text):
    """Make text safe for the built-in PDF font."""
    return str(text).encode("latin-1", "replace").decode("latin-1")
