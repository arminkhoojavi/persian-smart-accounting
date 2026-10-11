"""تست‌های endpoint «وضعیت فعلی کارگاه» (``GET /api/projects/{id}/<slug>/state``).

هدف این فایل اثبات همان چیزی است که رفع باگ از آن می‌آید: مرحله‌ی درست صفحه‌ی
کارگاه نباید به ``localStorage`` یک مرورگر خاص یا به زنده‌بودن job در حافظه‌ی
``JobManager`` گره خورده باشد. بنابراین:

* اجرای در جریان، از مسیر ``state`` و **بدون** فرستادن ``job_id`` هم پیدا می‌شود
  (شبیه‌سازی «مرورگر دوم»)،
* اجرای تمام‌شده پس از خالی‌کردن کامل ``JobManager`` (شبیه‌سازی ری‌استارت سرور) هم
  با داده‌ی کامل نتیجه برمی‌گردد،
* جداسازی پروژه/کارگاه روی همین endpoint هم برقرار است.

دقیقاً مثل بقیه‌ی تست‌های لایه‌ی API، نقطه‌ی شروع ترد پس‌زمینه‌ی هر پایپلاین با یک
نسخه‌ی synchronous (یا دروازه‌بندی‌شده) جایگزین می‌شود تا هیچ پردازش واقعی
(Tesseract/LibreOffice/LLM) اجرا نشود.
"""
from __future__ import annotations

import io

from fastapi.testclient import TestClient

from api.jobs.job_manager import job_manager
from api.main import app
from api.repositories import projects as projects_repo

USERNAME = "tester"
PASSWORD = "secret123"

SLUGS = ("checklist", "audit-summary", "budget-analysis")


# ---------------------------------------------------------------------------
# ابزارها
# ---------------------------------------------------------------------------
def _stub_checklist_kb(monkeypatch):
    """جلوگیری از ایندکس‌سازی واقعی پایگاه‌دانش (embedder/LLM واقعی)."""
    from api.services import checklist_kb_service

    class _FakeJoin:
        def resolve_false_questions(self, false_questions, checklist_results):
            return false_questions

    monkeypatch.setattr(checklist_kb_service, "start_indexing", lambda **kwargs: _FakeJoin())


def _xlsx(name: str):
    return (
        name,
        (
            "dummy.xlsx",
            io.BytesIO(b"bytes"),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ),
    )


def _pdf():
    return {
        "audit_report": (
            "گزارش.pdf",
            io.BytesIO(b"%PDF-1.4 x"),
            "application/pdf",
        )
    }


def _post_checklist(client: TestClient, project_id: int, entity: str = "سازمان الف"):
    return client.post(
        f"/api/projects/{project_id}/checklist/jobs",
        data={"entity_name": entity},
        files=dict(
            [
                _xlsx("revised_budget"),
                _xlsx("financial_statements"),
                _xlsx("balance_sheet"),
            ]
        ),
    )


def _post_summary(client: TestClient, project_id: int, org: str = "سازمان گزارش"):
    return client.post(
        f"/api/projects/{project_id}/audit-summary/jobs",
        data={"organization": org},
        files=_pdf(),
    )


def _post_budget(client: TestClient, project_id: int, org: str = "سازمان بودجه"):
    return client.post(
        f"/api/projects/{project_id}/budget-analysis/jobs",
        data={"organization": org},
        files=dict([_xlsx("budget_base_year"), _xlsx("budget_current_year")]),
    )


def _login(client: TestClient) -> None:
    response = client.post(
        "/login", data={"username": USERNAME, "password": PASSWORD}, follow_redirects=False
    )
    assert response.status_code == 303, "ورود کلاینت دوم ناموفق بود"


def _clear_job_manager() -> None:
    """خالی‌کردن کامل رجیستری job ها -- شبیه‌سازی ری‌استارت سرور."""
    with job_manager._lock:  # noqa: SLF001 -- فقط برای شبیه‌سازی state تازه در تست
        job_manager._jobs.clear()


def _state(client: TestClient, project_id: int, slug: str) -> dict:
    response = client.get(f"/api/projects/{project_id}/{slug}/state")
    assert response.status_code == 200, response.text
    return response.json()


# ---------------------------------------------------------------------------
# داده‌ی نتیجه‌ی ساختگی هر کارگاه
# ---------------------------------------------------------------------------
CHECKLIST_RESULT = {
    "summary": {
        "total": 10,
        "true_count": 9,
        "false_count": 1,
        "error_count": 0,
        "manual_count": 0,
        "compliance_rate": 90.0,
    },
    "warnings": ["یک هشدار نمونه"],
    "checklist_results": [
        {
            "question_id": "Q1",
            "question_text": "آیا بودجه اصلاحیه مطابق قانون است؟",
            "question_purpose": "بررسی تطابق بودجه",
            "is_evaluable": True,
            "status": "FALSE",
            "message": "عدم تطابق یافت شد.",
            "evaluation_condition": "A == B",
            "condition_breakdown": [{"condition": "A == B", "result": "FAILED"}],
            "extracted_data": [{"متغیر": "A", "مقدار استخراج‌شده": "100"}],
        }
    ],
    "committee_report": {
        "docx_bytes": b"checklist docx",
        "docx_filename": "گزارش_کمیسیون.docx",
        "used_audit_report_text": False,
    },
    "elapsed_seconds": 3.0,
}

SUMMARY_RESULT = {
    "docx_bytes": b"summary docx",
    "docx_filename": "خلاصه_گزارش_حسابرسی.docx",
    "warnings": [],
    "elapsed_seconds": 2.5,
    "source_filename": "گزارش.pdf",
    "summary_markdown": "# خلاصه گزارش\n\n- مورد مهم اول\n- مورد مهم دوم\n",
}


def _budget_result() -> dict:
    from budget_analysis.schemas import (
        AxisDashboardRow,
        BudgetAnalysisReport,
        ErrorMatrixRow,
        ExecutiveSummary,
        ItemNeedingClarification,
        ItemNeedingDecision,
        ReportMeta,
        RiskItem,
        SignificantFinding,
        TopFinding,
    )

    report = BudgetAnalysisReport(
        meta=ReportMeta(
            organization="سازمان بودجه",
            base_year="1402",
            current_year="1403",
            source_documents=["base.xlsx", "current.xlsx"],
        ),
        executive_summary=ExecutiveSummary(
            overall_status="هشدار مدیریتی", top_deviation="انحراف رشد بودجه"
        ),
        axis_dashboard=[
            AxisDashboardRow(
                axis="سقف عملکرد",
                status="هشدار مدیریتی",
                importance="بااهمیت",
                significant_findings_count=1,
                management_summary="جمع‌بندی محور",
            )
        ],
        error_matrix=[
            ErrorMatrixRow(
                criterion_id="c1",
                axis="سقف عملکرد",
                criterion="رشد بودجه",
                status="هشدار مدیریتی",
                importance="بااهمیت",
                form="فرم ۱",
                row="ردیف ۱",
                evidence="شواهد عددی",
                base_value=100,
                current_value=150,
                threshold=120,
                absolute_deviation=30,
                percentage_deviation=25,
            )
        ],
        top_findings=[
            TopFinding(
                rank=1,
                axis="سقف عملکرد",
                criterion="رشد بودجه",
                location="فرم ۱",
                observed_value=150,
                reference_value=120,
                deviation=30,
                deviation_unit="درصد",
                importance="بااهمیت",
                management_message="پیام مدیریتی",
            )
        ],
        significant_findings=[SignificantFinding(number=1, title="یافته‌ی اول")],
        risks=[RiskItem(description="ریسک اول")],
        items_needing_decision=[
            ItemNeedingDecision(subject="تصمیم اول", question="پرسش", proposed_action="اقدام")
        ],
        items_needing_clarification=[ItemNeedingClarification(subject="شفاف‌سازی اول")],
        closing_notes=["نکته‌ی پایانی"],
    )
    return {
        "report": report,
        "warnings": ["هشدار تحلیل بودجه"],
        "extraction_summary": [{"document": "base.xlsx", "unit": "میلیون ریال"}],
        "elapsed_seconds": 2.0,
        "docx_bytes": b"budget docx",
        "docx_filename": "گزارش_تحلیل_بودجه.docx",
    }


# ---------------------------------------------------------------------------
# شروع‌کننده‌های ساختگی
# ---------------------------------------------------------------------------
def _sync_done_starters(monkeypatch):
    """هر سه پایپلاین را با نسخه‌ی synchronous «تمام‌شده» جایگزین می‌کند."""
    import audit_pipeline
    import budget_analysis.pipeline as budget_pipeline
    import pipeline

    _stub_checklist_kb(monkeypatch)

    def checklist_starter(job, *args, **kwargs):
        job["status"] = "done"
        job["result"] = CHECKLIST_RESULT

    def summary_starter(job, *args, **kwargs):
        job["status"] = "done"
        job["result"] = SUMMARY_RESULT

    def budget_starter(job, *args, **kwargs):
        job["status"] = "done"
        job["result"] = _budget_result()

    monkeypatch.setattr(pipeline, "start_checklist_job", checklist_starter)
    monkeypatch.setattr(audit_pipeline, "start_audit_summary_job", summary_starter)
    monkeypatch.setattr(budget_pipeline, "start_budget_job", budget_starter)


def _gated_starters(monkeypatch) -> dict:
    """هر سه پایپلاین را با نسخه‌ای «قفل‌شده» در وضعیت running جایگزین می‌کند."""
    import audit_pipeline
    import budget_analysis.pipeline as budget_pipeline
    import pipeline

    _stub_checklist_kb(monkeypatch)
    gates: dict[str, dict] = {}

    def make_starter(kind: str):
        def _starter(job, *args, **kwargs):
            job["status"] = "running"
            job["stage"] = f"[{kind}] در حال پردازش (تست)"
            job["logs"] = ["شروع پردازش آزمایشی"]
            gates[kind] = job

        return _starter

    monkeypatch.setattr(pipeline, "start_checklist_job", make_starter("checklist"))
    monkeypatch.setattr(audit_pipeline, "start_audit_summary_job", make_starter("audit-summary"))
    monkeypatch.setattr(budget_pipeline, "start_budget_job", make_starter("budget-analysis"))
    return gates


# ---------------------------------------------------------------------------
# ۱) هیچ اجرایی نیست -> idle
# ---------------------------------------------------------------------------
def test_state_is_idle_when_no_run_exists(auth_client, project):
    for slug in SLUGS:
        assert _state(auth_client, project.id, slug)["state"] == "idle"


# ---------------------------------------------------------------------------
# ۲) اجرای در جریان بدون job_id ورودی دیده می‌شود (مرورگر دوم)
# ---------------------------------------------------------------------------
def test_state_reports_running_without_an_incoming_job_id(auth_client, project, monkeypatch):
    gates = _gated_starters(monkeypatch)

    started = _post_checklist(auth_client, project.id).json()

    # «مرورگر دوم»: هیچ job_id ای نمی‌فرستد و فقط وضعیت کارگاه را می‌پرسد.
    second = TestClient(app)
    _login(second)
    info = _state(second, project.id, "checklist")

    assert info["state"] == "running"
    assert info["job_id"] == started["job_id"]
    assert info["run_id"] == started["run_id"]
    assert info["status"] == "running"
    assert "تست" in info["stage"]
    assert gates["checklist"]["status"] == "running"


def test_state_running_takes_priority_over_a_previous_finished_run(
    auth_client, project, monkeypatch, wait_for_run
):
    """اگر اجرای قبلی تمام شده باشد و اجرای تازه‌ای شروع شود، «در جریان» اولویت دارد."""
    import pipeline

    _stub_checklist_kb(monkeypatch)

    first_started: list[dict] = []

    def first_starter(job, *args, **kwargs):
        job["status"] = "done"
        job["result"] = CHECKLIST_RESULT
        first_started.append(job)

    monkeypatch.setattr(pipeline, "start_checklist_job", first_starter)
    first = _post_checklist(auth_client, project.id).json()
    wait_for_run(project.id, first["run_id"])
    assert _state(auth_client, project.id, "checklist")["state"] == "done"

    # اجرای دوم (قفل‌شده) -- حالا باید «در جریان» دیده شود، نه نتیجه‌ی کهنه.
    gates: dict = {}

    def second_starter(job, *args, **kwargs):
        job["status"] = "running"
        job["stage"] = "[checklist] اجرای دوم"
        gates["job"] = job

    monkeypatch.setattr(pipeline, "start_checklist_job", second_starter)
    second = _post_checklist(auth_client, project.id).json()

    info = _state(auth_client, project.id, "checklist")
    assert info["state"] == "running"
    assert info["job_id"] == second["job_id"]
    assert gates["job"]["status"] == "running"


# ---------------------------------------------------------------------------
# ۳) اجرای تمام‌شده با JobManager خالی (شبیه‌سازی ری‌استارت سرور) -> done
# ---------------------------------------------------------------------------
def test_state_is_done_after_restart_for_checklist(
    auth_client, project, monkeypatch, wait_for_run
):
    _sync_done_starters(monkeypatch)
    started = _post_checklist(auth_client, project.id).json()
    wait_for_run(project.id, started["run_id"])

    _clear_job_manager()  # سرور ری‌استارت شد؛ هیچ job ای در حافظه نیست

    info = _state(auth_client, project.id, "checklist")
    assert info["state"] == "done"
    assert info["job_id"] is None
    assert info["run_id"] == started["run_id"]
    assert info["download_ready"] is True
    assert info["download_url"].endswith(f"/runs/{started['run_id']}/download")
    # داده‌ی کامل داشبورد (نه فقط لینک دانلود): فهرست پرسش‌ها + خلاصه
    assert info["results"]["items"][0]["question_id"] == "Q1"
    assert info["results"]["summary"]["false_count"] == 1
    assert info["results"]["report_ready"] is True


def test_state_is_done_after_restart_for_audit_summary(
    auth_client, project, monkeypatch, wait_for_run
):
    _sync_done_starters(monkeypatch)
    started = _post_summary(auth_client, project.id).json()
    wait_for_run(project.id, started["run_id"])

    _clear_job_manager()

    info = _state(auth_client, project.id, "audit-summary")
    assert info["state"] == "done"
    assert info["run_id"] == started["run_id"]
    assert info["download_ready"] is True
    assert info["results"]["source_filename"] == "گزارش.pdf"
    assert "مورد مهم اول" in info["results"]["summary_html"]


def test_state_is_done_after_restart_for_budget_analysis(
    auth_client, project, monkeypatch, wait_for_run
):
    _sync_done_starters(monkeypatch)
    started = _post_budget(auth_client, project.id).json()
    wait_for_run(project.id, started["run_id"])

    _clear_job_manager()

    info = _state(auth_client, project.id, "budget-analysis")
    assert info["state"] == "done"
    assert info["run_id"] == started["run_id"]
    assert info["download_ready"] is True
    results = info["results"]
    assert results["organization"] == "سازمان بودجه"
    assert results["current_year"] == "1403"
    assert results["matrix_total"] == 1
    assert results["deviation_total"] == 1
    assert results["axis_dashboard"][0]["axis"] == "سقف عملکرد"
    assert results["findings"][0]["title"] == "یافته‌ی اول"
    assert results["risks"][0]["description"] == "ریسک اول"
    assert results["report_ready"] is True


def test_state_is_done_reads_full_payload_from_disk_next_to_result_file(
    auth_client, project, monkeypatch, wait_for_run
):
    """فایل JSON نتیجه کنار فایل docx ذخیره می‌شود (بدون تغییر شکل جدول)."""
    from api import storage

    _sync_done_starters(monkeypatch)
    started = _post_checklist(auth_client, project.id).json()
    wait_for_run(project.id, started["run_id"])

    payload_path = storage.result_payload_relative_path(project.id, started["run_id"])
    assert payload_path == f"project-{project.id}/run-{started['run_id']}-result.json"
    assert storage.resolve(payload_path).is_file()
    assert storage.read_result_payload(payload_path)["items"][0]["question_id"] == "Q1"


# ---------------------------------------------------------------------------
# ۴) جداسازی: پروژه‌ی کاربر دیگر ۴۰۴، کارگاه دیگر idle
# ---------------------------------------------------------------------------
def test_state_of_another_users_project_is_404(auth_client, db_session, second_user):
    other_project = projects_repo.create(db_session, second_user.id, "پروژهٔ کاربر دیگر")
    for slug in SLUGS:
        response = auth_client.get(f"/api/projects/{other_project.id}/{slug}/state")
        assert response.status_code == 404


def test_state_of_one_workshop_is_not_visible_through_another(
    auth_client, project, monkeypatch, wait_for_run
):
    """اجرای یک کارگاه نباید از مسیر کارگاه دیگر به‌عنوان «تمام‌شده» دیده شود."""
    _sync_done_starters(monkeypatch)
    started = _post_checklist(auth_client, project.id).json()
    wait_for_run(project.id, started["run_id"])

    # با اینکه ردیف چک‌لیست «done» است، دو کارگاه دیگر باید idle بمانند.
    assert _state(auth_client, project.id, "checklist")["state"] == "done"
    assert _state(auth_client, project.id, "audit-summary")["state"] == "idle"
    assert _state(auth_client, project.id, "budget-analysis")["state"] == "idle"

    # همان جداسازی وقتی که job چک‌لیست هنوز در جریان است هم برقرار است.
    _gated_starters(monkeypatch)
    _post_checklist(auth_client, project.id)
    assert _state(auth_client, project.id, "checklist")["state"] == "running"
    assert _state(auth_client, project.id, "audit-summary")["state"] == "idle"
    assert _state(auth_client, project.id, "budget-analysis")["state"] == "idle"


# ---------------------------------------------------------------------------
# ۵) ری‌استارت سرور در میانه‌ی اجرا -> idle/error (نه رفتار مبهم)
# ---------------------------------------------------------------------------
def test_state_after_restart_mid_run_falls_back_cleanly(
    auth_client, project, monkeypatch, db_session
):
    """ردیف ناتمامی که job زنده‌اش رفته، به error تبدیل می‌شود و state پیام واضح می‌دهد."""
    from api.workshops import runs as workshop_runs

    _gated_starters(monkeypatch)
    started = _post_checklist(auth_client, project.id).json()

    _clear_job_manager()
    # همان کاری که ``api.main`` هنگام بالا آمدن انجام می‌دهد.
    workshop_runs.mark_orphaned_runs(db_session)

    info = _state(auth_client, project.id, "checklist")
    assert info["state"] == "error"
    assert info["run_id"] == started["run_id"]
    assert info["error"]  # پیام قابل‌نمایش فارسی


# ---------------------------------------------------------------------------
# ۶) دو کلاینت هم‌زمان همان job را از مسیر state دنبال می‌کنند
# ---------------------------------------------------------------------------
def test_two_clients_track_the_same_job_through_state(
    auth_client, project, monkeypatch, wait_for_run
):
    gates = _gated_starters(monkeypatch)
    second = TestClient(app)
    _login(second)

    started = _post_checklist(auth_client, project.id).json()

    # هر دو کلاینت (بدون اشتراک localStorage) همان job را می‌بینند.
    first_view = _state(auth_client, project.id, "checklist")
    second_view = _state(second, project.id, "checklist")
    assert first_view["state"] == second_view["state"] == "running"
    assert first_view["job_id"] == second_view["job_id"] == started["job_id"]

    # پایان کار: هر دو کلاینت (حتی با JobManager خالی) نتیجه‌ی کامل را می‌بینند.
    job = gates["checklist"]
    job["status"] = "done"
    job["result"] = CHECKLIST_RESULT
    wait_for_run(project.id, started["run_id"])
    _clear_job_manager()

    for client in (auth_client, second):
        info = _state(client, project.id, "checklist")
        assert info["state"] == "done"
        assert info["run_id"] == started["run_id"]
        assert info["results"]["items"][0]["question_id"] == "Q1"
