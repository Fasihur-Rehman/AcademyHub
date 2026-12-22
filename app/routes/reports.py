"""Enrollment and payment report page with CSV and PDF downloads."""

from fastapi import APIRouter, Request
from fastapi.responses import Response

from app.auth import require_approved_academy, require_role
from app.errors import ValidationError
from app.services.catalog import list_academy_batches, list_academy_courses
from app.services.report_export import report_csv, report_pdf
from app.services.reports import enrollment_report, payment_report
from app.utils import page_data, templates

router = APIRouter()


def _number(text):
    """Return an int for a filter value, or None when it is blank."""
    text = (text or "").strip()
    if not text:
        return None
    if not text.isdigit():
        raise ValidationError("Choose the course and batch from the lists.")
    return int(text)


def _download(kind, report, export, start, end):
    """Return the CSV or PDF file response."""
    name = f"{kind}-report-{start}-to-{end}"
    if export == "pdf":
        body = report_pdf(kind, report, f"{kind.title()} report {start} to {end}")
        return Response(body, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'})
    return Response(report_csv(kind, report), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})


def _build(kind, academy_id, start, end, course_id, batch_id):
    """Run the chosen report."""
    make = payment_report if kind == "payment" else enrollment_report
    return make(academy_id, start, end, course_id, batch_id)


@router.get("/academy/reports")
def reports_page(request: Request, kind: str = "enrollment", start: str = "", end: str = "",
                 course_id: str = "", batch_id: str = "", export: str = ""):
    """Show the report form and, when dates are given, the report."""
    user = require_role(request, "academy_admin")
    academy_id = require_approved_academy(user)
    kind = "payment" if kind == "payment" else "enrollment"
    context = page_data(request, user=user)
    context.update(kind=kind, start=start, end=end, course_id=course_id, batch_id=batch_id,
                   courses=list_academy_courses(academy_id), batches=list_academy_batches(academy_id),
                   report=None)
    if start or end:
        try:
            report = _build(kind, academy_id, start, end, _number(course_id), _number(batch_id))
        except ValidationError as error:
            context["error"] = str(error)
            return templates.TemplateResponse(request, "reports/reports.html", context)
        if export in ("csv", "pdf") and report["total"]:
            return _download(kind, report, export, start.strip(), end.strip())
        context["report"] = report
    return templates.TemplateResponse(request, "reports/reports.html", context)
