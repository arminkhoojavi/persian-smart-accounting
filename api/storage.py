"""ذخیره‌سازی فایل‌های نتیجه روی دیسک.

قاعده‌ی این فاز: از هر اجرا فقط **خروجی** نگه داشته می‌شود (مثلاً گزارش Word)؛
فایل‌های ورودی کاربر همچنان مثل قبل پس از پایان پردازش حذف می‌شوند
(``pipeline.cleanup_workdir`` / ``audit_pipeline.cleanup_audit_workdir``).

ساختار دیسک::

    <results_dir>/
        پروژه-<project_id>/          ← با حذف پروژه، کل این پوشه پاک می‌شود
            run-<run_id>-<نام امن>.docx

مسیر ذخیره‌شده در پایگاه‌داده **نسبی** است (نسبت به ``results_dir``) تا جابه‌جا
کردن پوشه‌ی داده‌ها ردیف‌های قبلی را خراب نکند. هر خواندن از دیسک از
``resolve`` عبور می‌کند و مسیرهایی که به بیرون از ``results_dir`` اشاره کنند
رد می‌شوند (تا یک ردیف دست‌کاری‌شده نتواند فایل دلخواه سرور را بخواند/پاک کند).
"""
from __future__ import annotations

import json
import logging
import re
import shutil
from pathlib import Path
from typing import Any, Optional

from api.config import get_settings

logger = logging.getLogger(__name__)

_UNSAFE_CHARS_RE = re.compile(r"[^\w\u0600-\u06FF.\-]+")


def results_root() -> Path:
    root = Path(get_settings().results_dir)
    root.mkdir(parents=True, exist_ok=True)
    return root


def project_dir(project_id: int) -> Path:
    return results_root() / f"project-{project_id}"


def _safe_filename(name: str) -> str:
    """نام فایل را برای ذخیره روی دیسک امن می‌کند (نام اصلی برای دانلود حفظ می‌شود)."""
    candidate = _UNSAFE_CHARS_RE.sub("_", Path(name).name).strip("._") or "result"
    return candidate[:120]


def save_result_file(
    project_id: int, run_id: int, filename: str, content: bytes
) -> tuple[str, Path]:
    """فایل نتیجه را ذخیره می‌کند و ``(مسیر نسبی, مسیر مطلق)`` برمی‌گرداند."""
    directory = project_dir(project_id)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"run-{run_id}-{_safe_filename(filename)}"
    path.write_bytes(content)

    relative = path.relative_to(results_root()).as_posix()
    logger.info("result file saved for project=%s run=%s (%s bytes)", project_id, run_id, len(content))
    return relative, path


def resolve(relative_path: str) -> Path | None:
    """مسیر نسبی ذخیره‌شده در پایگاه‌داده را به مسیر مطلق امن تبدیل می‌کند."""
    root = results_root().resolve()
    try:
        path = (root / relative_path).resolve()
    except OSError:  # pragma: no cover - مسیر نامعتبر
        return None
    if not path.is_relative_to(root):
        logger.warning("refusing to resolve result path outside results dir: %r", relative_path)
        return None
    return path


def read_result_file(relative_path: str) -> bytes | None:
    path = resolve(relative_path)
    if path is None or not path.is_file():
        return None
    return path.read_bytes()


# ---------------------------------------------------------------------------
# داده‌ی کامل نتیجه (JSON) -- کنار فایل نتیجه (مثلاً docx) ذخیره می‌شود
# ---------------------------------------------------------------------------
def result_payload_relative_path(project_id: int, run_id: int) -> str:
    """مسیر نسبی قطعی فایل JSON نتیجه‌ی یک اجرا.

    مسیر از ``(project_id, run_id)`` ساخته می‌شود (نه از یک ستون پایگاه‌داده)،
    بنابراین هیچ تغییری در شکل جدول ``workshop_runs`` لازم نیست: ``run_id`` کلید
    اصلی و در کل سیستم یکتاست، پس این مسیر هرگز با اجرای دیگری تصادم ندارد.
    """
    return f"project-{project_id}/run-{run_id}-result.json"


def save_result_payload(project_id: int, run_id: int, payload: dict[str, Any]) -> str:
    """داده‌ی کامل نتیجه (همان ساختاری که endpoint زنده‌ی ``.../results``
    برمی‌گرداند) را به‌صورت JSON کنار فایل نتیجه ذخیره می‌کند.

    این داده پیش‌تر فقط در حافظه‌ی فرآیند (دیکشنری job) وجود داشت و با ری‌استارت
    سرور یا از دست رفتن ``localStorage`` از بین می‌رفت؛ حالا ماندگار است تا هر
    مرورگر/دستگاهی بتواند داشبورد کامل نتیجه را بازسازی کند.

    خروجی، مسیر نسبی ذخیره‌شده (نسبت به ``results_dir``) است.
    """
    directory = project_dir(project_id)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"run-{run_id}-result.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    logger.info(
        "result payload saved for project=%s run=%s (%s bytes)",
        project_id,
        run_id,
        len(payload),
    )
    return path.relative_to(results_root()).as_posix()


def read_result_payload(relative_path: str) -> Optional[dict[str, Any]]:
    """JSON نتیجه را می‌خواند یا ``None`` (فایل غایب/خراب نباید اجرا را بشکند)."""
    path = resolve(relative_path)
    if path is None or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("stored result payload is unreadable: %r", relative_path, exc_info=True)
        return None
    return data if isinstance(data, dict) else None


def delete_result_file(relative_path: str) -> None:
    path = resolve(relative_path)
    if path is not None and path.is_file():
        path.unlink(missing_ok=True)


def delete_project_files(project_id: int) -> None:
    """کل پوشه‌ی نتیجه‌های یک پروژه را پاک می‌کند (شامل فایل‌های یتیم احتمالی)."""
    directory = project_dir(project_id)
    if directory.exists():
        shutil.rmtree(directory, ignore_errors=True)
        logger.info("result files removed for project=%s", project_id)
