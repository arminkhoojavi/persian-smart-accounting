"""مدل‌های Pydantic مشترک بین کارگاه‌های مختلف (چک‌لیست و خلاصه‌سازی گزارش)."""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel

# منبع واحد برای مقادیر معتبر وضعیت job -- هر دو کارگاه (چک‌لیست و خلاصه‌سازی
# گزارش) دقیقاً همین چهار مقدار را تولید می‌کنند (نگاه کنید
# ``pipeline.new_checklist_job`` / ``audit_pipeline.new_audit_job`` و
# ``JobManager.create`` که وضعیت اولیه را به "pending" نرمال‌ایز می‌کند).
JobStatus = Literal["pending", "running", "done", "error"]

# حالت‌های ممکن «وضعیت فعلی یک کارگاه در یک پروژه» -- منبع واحد این واژگان
# (``api/workshops/runs.py::build_workshop_state``).
WorkshopState = Literal["idle", "running", "done", "error"]


class StartJobResponse(BaseModel):
    """پاسخ شروع یک اجرا.

    ``run_id`` شناسه‌ی ردیف تاریخچه‌ی همان اجرا در پروژه است -- با آن می‌توان
    نتیجه را دانلود کرد (``/api/projects/<id>/<workshop>/runs/<run_id>/download``)
    حتی بعد از اینکه job از حافظه‌ی سرور خارج شد.
    """

    job_id: str
    run_id: int


class WorkshopStateResponse(BaseModel):
    """«وضعیت فعلی این کارگاه در این پروژه» -- مستقل از هر ``job_id`` ورودی.

    این پاسخ منبع واحد حقیقت صفحه‌ی کارگاه است و جای تصمیم‌گیری بر پایه‌ی
    ``localStorage`` را می‌گیرد؛ بنابراین باز کردن یک پروژه در مرورگر/دستگاه
    دیگری یا پس از ری‌استارت سرور هم مرحله‌ی درست (پردازش زنده / داشبورد نتیجه)
    را نشان می‌دهد.

    * ``state="running"`` -- ``job_id``/``status``/``stage``/``progress``/``logs``
      اجرای در جریان (برای ادامه‌ی polling همان job).
    * ``state="done"`` -- ``run_id`` + ``results`` (داده‌ی کامل داشبورد نتایج،
      همان ساختار ``.../jobs/{job_id}/results``) + ``download_url``.
    * ``state="error"`` -- ``error`` پیام آخرین اجرای ناموفق (کاربر از صفحه‌ی
      آپلود دوباره شروع می‌کند).
    * ``state="idle"`` -- هنوز هیچ اجرایی برای این کارگاه در این پروژه ثبت نشده
      (یا اجرای ناتمامی مانده که job زنده‌اش از حافظه رفته است).
    """

    state: WorkshopState
    job_id: Optional[str] = None
    run_id: Optional[int] = None
    status: Optional[JobStatus] = None
    stage: str = ""
    progress: int = 0
    logs: list[str] = []
    error: Optional[str] = None
    # داده‌ی کامل نتیجه فقط در حالت ``done`` معنا دارد. برای اجراهای قدیمی که
    # payload ذخیره نکرده‌اند ممکن است ``None`` باشد.
    results: Optional[dict[str, Any]] = None
    download_url: Optional[str] = None
    download_ready: bool = False
    created_at: Optional[str] = None
    finished_at: Optional[str] = None
