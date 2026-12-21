#!/usr/bin/env python3
"""ModeIO Agent Skills CLI: shared by modeio-redaction, modeio-compliance, and modeio-safety.

  redact <file | ->                     redact a local file, or text from stdin when path is "-"
  compliance <local | cross-border>     assess single-jurisdiction or cross-border compliance risk
  safety <content | instruction>        assess content safety or agent instruction safety
  setup                                 check the API key with ModeIO, then save it for later runs

Every run prints one JSON object on stdout. ``status`` is the caller's next step and ``user_message`` is what to
tell the user. Exit codes: 0 completed or saved, 1 error, 2 setup_required, 3 pending.
"""

from __future__ import annotations

import argparse
import errno
from collections.abc import Callable, Mapping
import getpass
import hashlib
import json
import os
from pathlib import Path
import secrets
import shlex
import sys
import time
from typing import Any
from urllib.parse import urlparse

_SCRIPT_DIR = Path(__file__).resolve().parent
# Packaged Skills carry modeio_client.py beside modeio.py; repository checkouts import from adapters/shared.
_CLIENT_DIR = next(
    (
        candidate
        for candidate in (_SCRIPT_DIR, _SCRIPT_DIR.parents[1] / "shared", _SCRIPT_DIR.parents[2] / "shared")
        if (candidate / "modeio_client.py").is_file()
    ),
    _SCRIPT_DIR,
)
sys.path.insert(0, str(_CLIENT_DIR))

from modeio_client import (  # noqa: E402
    BUILT_IN_CATEGORIES,
    BUILT_IN_LABELS,
    DEFAULT_BASE_URL,
    ENGLISH,
    KEY_ADVICE,
    localized,
    FILE_TYPES,
    MAX_INPUT_BYTES,
    MAX_SYNC_TEXT_CHARS,
    OUTPUT_FORMATS,
    TERMINAL_STATUSES,
    TEXT_FILE_NAME,
    CompletedOutput,
    ModeIOApiError,
    ModeIOClient,
    WaitTimeout,
    generate_idempotency_key,
    pick,
    redacted_name,
)

API_KEY_ENV = "MODEIO_CN_API_KEY"
BASE_URL_ENV = "MODEIO_CN_API_BASE_URL"
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
# One run waits at most this long, under the two-minute command limit common to agent hosts; --resume continues.
WAIT_SECONDS = 100
SETUP_WAIT_SECONDS = 20
# Hosts truncate tool output around 10-30K characters, so longer redacted text goes to a file instead of stdout.
INLINE_TEXT_LIMIT = 20_000
EXIT_CODES = {"completed": 0, "saved": 0, "error": 1, "setup_required": 2, "pending": 3}
WHERE_TO_FIND_KEY = localized(
    "API Key 在 ModeIO 控制台的「API Keys」页面创建", "Create a key under API keys in the ModeIO console"
)
CATEGORY_LABELS = {**BUILT_IN_LABELS, "custom_term": localized("自定义词条", "Custom term")}
SUPPORTED = localized(
    "能脱敏 .txt、.md、.docx、.pptx、.pdf、.png、.jpg/.jpeg、.webp、.csv 和 .xlsx 文件，或直接粘贴的文字",
    "supports .txt, .md, .docx, .pptx, .pdf, .png, .jpg, .jpeg, .webp, .csv and .xlsx files or pasted text",
)
UNSUPPORTED_ADVICE = localized(
    "可以把内容另存为受支持的格式再脱敏，或者把要脱敏的文字直接发过来。",
    "Save the file in a supported format or paste the text.",
)
UNKNOWN_SUBMISSION = localized(
    "请先到 ModeIO 控制台的「脱敏任务」页面确认：已有这次的任务，就用 --resume <任务 ID> 取回结果；没有，再重新运行。"
    "已提交时直接重新运行会新建任务并再次扣费。",
    "Check Jobs in the ModeIO console first. If the job exists, use --resume <job ID> to retrieve it. Otherwise run the command again. Resubmitting an existing job creates another billable job.",
)
COMPLIANCE_DISCLAIMER = localized(
    "以上评估由模型辅助生成，仅供参考，不构成法律意见、认证或审批；法规依据未经独立核验，可更换法域或法规重新评估。",
    "This model-assisted assessment is for reference only and provides no legal advice, certification or approval. The legal references have not been independently verified. You can change the jurisdiction or law and assess again.",
)
SAFETY_DISCLAIMER = localized(
    "以上评估由模型辅助生成，仅供参考；平台不阻断或执行任何操作（enforced 为 false）。",
    "This model-assisted assessment is for reference only. ModeIO does not block or execute actions (enforced is false).",
)
ASSESSMENT_ENDPOINT_TO_SKILL = {
    "/v1/compliance/local": "compliance local",
    "/v1/compliance/cross-border": "compliance cross-border",
    "/v1/safety/content": "modeio-safety（safety content）",
    "/v1/safety/instruction": "modeio-safety（safety instruction）",
    "/v1/redactions/text": "modeio-redaction（redact -）",
}
RESULT_LIMITS = localized(
    "脱敏结果不提供还原功能。外发前请复核是否有遗漏。",
    "Redacted content cannot be restored from the copy using ModeIO. Review the result before sharing.",
)
# Describe visible content in the delivered copy.
DOCUMENT_OUTPUT_NOTES = {
    "markdown": localized(
        "副本是 Markdown，仅含从可见页面识别并脱敏的文字，可能有漏字或顺序变化。",
        "The Markdown copy contains redacted text from the visible pages. Some text may be missing or out of order.",
    ),
    "pptx": localized(
        "副本是 PPTX，每页只有一张涂黑后的图片，文字不可编辑。",
        "The PPTX contains one redacted image per slide. The text is not editable.",
    ),
    "pdf": localized("副本是 PDF，每页只有一张涂黑后的图片。", "The PDF contains one redacted image per page."),
    "image": localized(
        "副本是像素涂黑后的图片，原图元数据已剥离；非文字内容（人像、印章、签名等）原样保留。",
        "The image has been redacted and its original metadata removed. Faces, stamps, signatures and other non-text elements remain visible.",
    ),
    "csv": localized(
        "副本是脱敏后的 UTF-8 CSV，保留原表行列结构。", "The UTF-8 CSV preserves the original rows and columns."
    ),
    "xlsx": localized(
        "副本是新建的 Excel 工作簿（仅含脱敏后的可见纯值），原文件的公式、隐藏表/行列、批注和元数据不在副本里。",
        "The new workbook contains only visible, redacted values. Original formulas, hidden sheets, rows and columns, comments and file metadata are omitted.",
    ),
}
DOCUMENT_TYPES = {"docx", "pptx", "pdf", "image", "csv", "xlsx"}
BILLING_UNITS = {"character": localized("个字符", "characters"), "page": localized("页", "pages")}
FAILED_JOB_STATUSES = TERMINAL_STATUSES - {"completed"}
# os.link errors that mean the file system has no hard links, so publishing falls back to exclusive create.
NO_HARD_LINK_ERRNOS = {errno.EPERM, errno.EXDEV, errno.EMLINK, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS}
# A submitted job that hit one of these can still deliver, so the caller resumes it instead of submitting again.
TRANSIENT_CODES = {"MODEIO_REQUEST_FAILED", "MODEIO_OPERATION_TIMEOUT"}
BUSY_CODES = {
    "RATE_LIMIT_EXCEEDED",
    "ACTIVE_JOB_LIMIT_EXCEEDED",
    "ACTIVE_REQUEST_LIMIT_EXCEEDED",
    "SERVICE_OVERLOADED",
    "SEMANTIC_DETECTION_UNAVAILABLE",
    "MODEL_UNAVAILABLE",
}


PRESERVE_NONE_FIELDS = frozenset({"billing"})


class Outcome(Exception):
    """A finished run: ``output`` is the JSON object printed on stdout."""

    def __init__(self, status: str, user_message: str, **fields: Any) -> None:
        self.output = {
            "status": status,
            "user_message": user_message,
            **{k: v for k, v in fields.items() if v is not None or k in PRESERVE_NONE_FIELDS},
        }
        super().__init__(user_message)


def credentials_path(base_url: str = DEFAULT_BASE_URL) -> Path:
    path = Path.home() / ".modeio" / "cn.json"
    if base_url == DEFAULT_BASE_URL:
        return path
    # A local test server must never inherit or overwrite the saved site credential.
    origin = hashlib.sha256(base_url.encode()).hexdigest()[:16]
    return path.with_name(f"{path.stem}-local-{origin}.json")


def read_saved_key(path: Path) -> str:
    """The saved API key, or "" when there is none; other fields, such as an address saved by older versions, are ignored."""
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    key = saved.get("api_key") if isinstance(saved, dict) else None
    return key.strip() if isinstance(key, str) else ""


def write_credentials(path: Path, api_key: str) -> None:
    """Owner-only file, replaced atomically."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
    try:
        with os.fdopen(
            os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8"
        ) as handle:
            json.dump({"api_key": api_key}, handle, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def api_base_url(environ: Mapping[str, str]) -> str:
    """Allow only the Mainland China origin and local test servers."""
    value = environ.get(BASE_URL_ENV, "").strip().rstrip("/")
    if not value or value == DEFAULT_BASE_URL:
        return DEFAULT_BASE_URL
    try:
        parsed = urlparse(value)
        if (
            parsed.scheme in {"http", "https"}
            and parsed.hostname in LOOPBACK_HOSTS
            and parsed.port != 0
            and parsed.username is None
            and parsed.password is None
            and not (parsed.path or parsed.params or parsed.query or parsed.fragment)
        ):
            return value
    except ValueError:
        pass
    message = (
        f"Unset {BASE_URL_ENV} to use the Mainland China service at {DEFAULT_BASE_URL}. Only local addresses are supported for testing."
        if ENGLISH
        else f"请删除环境变量 {BASE_URL_ENV} 以使用中国大陆服务 {DEFAULT_BASE_URL}。开发测试仅允许本机地址。"
    )
    raise Outcome("error", message, code="MODEIO_API_BASE_URL_INVALID")


def check_network(base_url: str) -> str:
    """What to check when ModeIO cannot be reached; the address only when the user replaced the built-in one."""
    return (
        localized("请检查网络", "Check your network connection")
        if base_url == DEFAULT_BASE_URL
        else (
            f"Check your network connection and {BASE_URL_ENV}" if ENGLISH else f"请检查网络和环境变量 {BASE_URL_ENV}"
        )
    )


def script_command(*arguments: str) -> str:
    """A command line for this script with its absolute path, quoted for the platform's shell."""
    script = str(Path(__file__).resolve())
    if os.name == "nt":
        return " ".join(["python", *(f'"{part}"' if " " in part else part for part in (script, *arguments))])
    return " ".join(["python3", *(shlex.quote(part) for part in (script, *arguments))])


def setup_command() -> str:
    """The command a user runs in their own terminal, so the key never passes through the conversation."""
    return script_command("setup")


def resume_command(source: str, output_dir: Path | None, job_id: str) -> str:
    """The command that fetches an existing job instead of submitting the document again."""
    extra = ("--output-dir", str(output_dir)) if output_dir is not None else ()
    return script_command("redact", source, "--resume", job_id, *extra)


def setup_required(
    reason: str,
    *,
    then: str = localized("完成后告诉我，我接着处理。", "Let me know when you are ready to continue."),
    **fields: Any,
) -> Outcome:
    """The run needs an API key: absent, or refused by ModeIO."""
    command = setup_command()
    message = (
        f"{reason} {WHERE_TO_FIND_KEY}. Run {command} in your terminal to enter the key privately, or set {API_KEY_ENV} before starting the agent. {then}"
        if ENGLISH
        else f"{reason}{WHERE_TO_FIND_KEY}。请在你自己的终端运行 {command}，按提示填写，Key 不会出现在对话里；"
        f"也可以在启动智能体之前设置环境变量 {API_KEY_ENV}。{then}"
    )
    return Outcome("setup_required", message, setup_command=command, **fields)


def load_config(environ: Mapping[str, str], credentials: Path | None) -> tuple[str, str]:
    """The API key (environment variable first, then the saved file) and the API address."""
    base_url = api_base_url(environ)
    path = credentials if credentials is not None else credentials_path(base_url)
    api_key = environ.get(API_KEY_ENV, "").strip() or read_saved_key(path)
    if not api_key:
        raise setup_required(localized("第一次使用需要 ModeIO 的 API Key。", "A ModeIO API key is required."))
    return api_key, base_url


def classify_input(input_path: Path) -> str:
    """The MIME type of a supported, readable, non-empty file within the size limit."""
    extension = input_path.suffix.lower().lstrip(".")
    if extension not in FILE_TYPES:
        kind = (
            (f"the {input_path.suffix} file" if ENGLISH else f"「{input_path.suffix}」文件")
            if input_path.suffix
            else localized("这个文件", "this file")
        )
        raise Outcome(
            "error",
            (
                f"Unable to process {kind}. ModeIO {SUPPORTED}. {UNSUPPORTED_ADVICE}"
                if ENGLISH
                else f"ModeIO {SUPPORTED}，{kind}不能处理。{UNSUPPORTED_ADVICE}"
            ),
            code="UNSUPPORTED_FILE",
        )
    if not input_path.is_file():
        raise Outcome(
            "error",
            (f"File not found: {input_path}" if ENGLISH else f"找不到文件：{input_path}"),
            code="INPUT_FILE_NOT_FOUND",
        )
    size = input_path.stat().st_size
    if size <= 0:
        raise Outcome("error", localized("文件是空的，没有可脱敏的内容。", "The file is empty."), code="EMPTY_INPUT")
    if size > MAX_INPUT_BYTES:
        limit = MAX_INPUT_BYTES // (1024 * 1024)
        raise Outcome(
            "error",
            (
                f"This file exceeds the {limit} MB limit. Split it into smaller files."
                if ENGLISH
                else f"文件超过 {limit} MB 的上限。可以拆成几份分别脱敏。"
            ),
            code="PAYLOAD_TOO_LARGE",
        )
    return FILE_TYPES[extension]


def summary_sentence(job: Mapping[str, Any]) -> str:
    total, counts = job.get("redaction_count"), job.get("category_counts")
    if total == 0:
        return localized("没有找到需要遮盖的内容。", "No matches were found.")
    if not isinstance(total, int):
        return ""
    if isinstance(counts, dict) and counts:
        parts = localized("、", ", ").join(
            (
                f"{CATEGORY_LABELS.get(name, name)}: {count}"
                if ENGLISH
                else f"{CATEGORY_LABELS.get(name, name)} {count} 处"
            )
            for name, count in counts.items()
        )
        return f"Redactions: {total} ({parts})." if ENGLISH else f"共遮盖 {total} 处：{parts}。"
    return f"Redactions: {total}." if ENGLISH else f"共遮盖 {total} 处。"


def billing_sentence(record: Mapping[str, Any]) -> str:
    usage = record.get("usage")
    billing = record.get("billing")
    if not isinstance(billing, dict) or billing.get("amount") is None:
        return ""
    quantity = usage.get("quantity") if isinstance(usage, dict) else None
    unit = BILLING_UNITS.get(str(usage.get("unit"))) if isinstance(usage, dict) else None
    basis = (
        (f"for {quantity} {unit}" if ENGLISH else f"按 {quantity} {unit}") if isinstance(quantity, int) and unit else ""
    )
    return (
        f"Charge: {billing['amount']} {billing.get('currency') or ''} {basis}"
        if ENGLISH
        else f"本次{basis}扣费 {billing['amount']} {billing.get('currency') or ''}"
    ).rstrip() + localized("。", ".")


def output_note(job: Mapping[str, Any]) -> str:
    if job.get("input_type") in {"csv", "xlsx"} and job.get("output_format") == "markdown":
        return localized(
            "副本是 Markdown，包含脱敏后的表格文字。", "The Markdown copy contains the redacted table text."
        )
    return (
        DOCUMENT_OUTPUT_NOTES.get(str(job.get("output_format")), "") if job.get("input_type") in DOCUMENT_TYPES else ""
    )


def job_fields(job: Mapping[str, Any]) -> dict[str, Any]:
    return pick(
        job,
        "job_id",
        "output_format",
        "redaction_style",
        "redaction_count",
        "detected_categories",
        "category_counts",
        "usage",
        "billing",
    )


def publish_copy(content: bytes, output_dir: Path, name: Callable[[str], str]) -> Path:
    """Publish ``content`` as ``name(".redacted")`` in ``output_dir`` without ever replacing a file.

    Naming and writing are one step, so two runs on the same file cannot both claim one name: each candidate is
    claimed exclusively; a taken name holding the same bytes is reused, any other moves on to ``.redacted-2`` and on.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    temporary = output_dir / f".{name('')}.modeio-{secrets.token_hex(6)}.tmp"
    try:
        with open(temporary, "xb") as handle:
            handle.write(content)
        for index in range(1, 100):
            candidate = output_dir / name(".redacted" if index == 1 else f".redacted-{index}")
            if claim(temporary, candidate, content) or holds(candidate, content):
                return candidate
        raise OSError(
            (
                f"Too many copies with the same name in {output_dir}"
                if ENGLISH
                else f"{output_dir} 里已有太多同名的脱敏副本"
            )
        )
    finally:
        temporary.unlink(missing_ok=True)


def claim(temporary: Path, destination: Path, content: bytes) -> bool:
    """Create ``destination`` with ``content`` only if no entry has that name; ``False`` when one does."""
    try:
        # A hard link publishes the finished file atomically and fails when the name exists.
        os.link(temporary, destination)
        return True
    except FileExistsError:
        return False
    except OSError as error:
        if error.errno not in NO_HARD_LINK_ERRNOS:
            raise
    # File systems without hard links (FAT, some network shares): exclusive create, then write.
    try:
        with open(destination, "xb") as handle:
            handle.write(content)
        return True
    except FileExistsError:
        return False


def holds(path: Path, content: bytes) -> bool:
    """A regular file (not a link to one elsewhere) whose bytes are exactly ``content``."""
    return path.is_file() and not path.is_symlink() and path.read_bytes() == content


def save_copy(content: bytes, output_dir: Path, name: Callable[[str], str], record: Mapping[str, Any]) -> Path:
    """Write the redacted copy. A file job keeps its completed job, so the same command can fetch it again."""
    try:
        destination = publish_copy(content, output_dir, name)
    except OSError as error:
        reason = (
            f"Redaction finished, but the file could not be saved in {output_dir}. {error.strerror or error}."
            if ENGLISH
            else f"脱敏已经完成，但副本写不进 {output_dir}：{error.strerror or error}。"
        )
        if job_id := record.get("job_id"):
            advice = (
                f"Choose a different --output-dir and use --resume {job_id} to retrieve the result without another charge."
                if ENGLISH
                else f"换一个保存目录（--output-dir），加上 --resume {job_id} 重新运行即可取回，不会重复扣费。"
            )
        else:
            advice = localized(
                "换一个保存目录（--output-dir）后重新运行，会重新脱敏并按这一次扣费。",
                "Change --output-dir and run the command again. The new request is billed separately.",
            )
        raise Outcome("error", reason + advice, code="LOCAL_IO_ERROR", **job_fields(record)) from error
    return destination.resolve()


def completed_file(result: CompletedOutput, input_path: Path, output_dir: Path) -> dict[str, Any]:
    def name(marker: str) -> str:
        return redacted_name(input_path.name, result.output_file, marker)

    destination = save_copy(result.content, output_dir, name, result.job)
    if result.job.get("output_format") == "json":
        message = (
            f"Detection report saved to {destination}. The original file was not redacted. {billing_sentence(result.job)}"
            if ENGLISH
            else f"已保存检测报告到 {destination}。原文件未脱敏。{billing_sentence(result.job)}"
        )
    else:
        message = (
            f"Redacted copy saved to {destination}. {output_note(result.job)} {summary_sentence(result.job)} The original file is unchanged. {RESULT_LIMITS} {billing_sentence(result.job)}"
            if ENGLISH
            else f"已生成脱敏副本：{destination}。{output_note(result.job)}{summary_sentence(result.job)}"
            f"原文件没有改动。{RESULT_LIMITS}{billing_sentence(result.job)}"
        )
    return Outcome("completed", message, output_path=str(destination), **job_fields(result.job)).output


def completed_text(text: str, record: Mapping[str, Any], fields: Mapping[str, Any], output_dir: Path) -> dict[str, Any]:
    """Short results go back inline; hosts truncate long tool output, so longer ones are saved to a file."""
    tail = localized("", " ").join(filter(None, (summary_sentence(record), RESULT_LIMITS, billing_sentence(record))))
    if len(text) <= INLINE_TEXT_LIMIT:
        return Outcome(
            "completed",
            (f"The redacted text is in redacted_text. {tail}" if ENGLISH else f"脱敏后的文字见 redacted_text。{tail}"),
            redacted_text=text,
            **fields,
        ).output
    destination = save_copy(text.encode("utf-8"), output_dir, lambda marker: f"modeio-text{marker}.txt", record)
    return Outcome(
        "completed",
        (
            f"The redacted text was saved to {destination}. {tail}"
            if ENGLISH
            else f"脱敏后的文字较长，已保存到：{destination}。{tail}"
        ),
        output_path=str(destination),
        **fields,
    ).output


def join_sentences(first: str, second: str) -> str:
    """Chinese sentences join without a space; anything else gets one."""
    return f"{first}{second}" if first[-1:] in "。！？；" else f"{first} {second}"


def failure(error: ModeIOApiError, base_url: str, resume: Callable[[str], str] | None = None) -> Outcome:
    """Turn a file job's client error into the caller's next step, keeping the Problem ``code`` and ``detail``.

    "Nothing submitted, nothing charged" is said only when the API refused the create request. Whenever a job may
    exist, the message says to fetch it (``--resume``) or confirm it first, and that submitting again charges again.
    """
    job, code, detail = error.job, error.code, error.detail
    job_id = str(job.get("job_id") or "")
    fields: dict[str, Any] = {
        "code": code,
        "detail": detail,
        "http_status": error.status_code,
        **pick(job, "job_id", "request_id"),
    }
    if job.get("status"):
        fields["job_status"] = job["status"]
    # A job that was created and has not failed may be running or done, and may already be settled: fetch it again.
    job_created = bool(job_id) and job.get("status") not in FAILED_JOB_STATUSES and code != "NOT_FOUND"
    command = (
        resume(job_id)
        if job_created and resume
        else (f"the original command with --resume {job_id}" if ENGLISH else f"原命令加上 --resume {job_id}")
    )
    if job_created and resume:
        fields["resume_command"] = command
    if error.status_code == 401:
        reason = localized(
            "ModeIO 不接受这个 API Key（可能输错、已删除或已停用）。",
            "ModeIO rejected this key. It may be incorrect, deleted or disabled.",
        )
        if not job_created:
            return setup_required(reason, **fields)
        then = (
            f"Let me know when the key is ready. I will run {command} to retrieve job {job_id}. Resubmitting creates another billable job."
            if ENGLISH
            else f"完成后告诉我，我会运行 {command} 取回任务 {job_id} 的结果；不要重新提交，那会新建任务并再次扣费。"
        )
        return setup_required(reason, then=then, **fields)
    transient = code in TRANSIENT_CODES or error.status_code == 429 or (error.status_code or 0) >= 500
    if job_created and transient:
        return Outcome(
            "pending",
            localized(
                "已经提交，结果暂时没取回来，稍后继续取。", "The job was submitted. Check for its result again later."
            ),
            **fields,
        )
    if job.get("status") == "expired" or code == "OUTPUT_EXPIRED":
        return Outcome(
            "error",
            localized(
                "这个任务的结果已过期，无法再下载。重新脱敏会新建任务并再次扣费。",
                "This result has expired. Running the command again creates another billable job.",
            ),
            **fields,
        )
    if code == "NOT_FOUND" and job_id:
        message = (
            f"Job {job_id} was not found. Check the ID and use a redaction key from the project that owns this job."
            if ENGLISH
            else f"ModeIO 找不到任务 {job_id}：请核对任务 ID，并使用任务所在项目具备检测与脱敏权限的密钥。"
        )
        return Outcome("error", message, **fields)
    if code in KEY_ADVICE:
        guidance = (
            f"Run {command} to retrieve the existing job." if ENGLISH else f"用 {command} 取回原任务。"
        ) if job_created else localized("这次没有扣费。", "No charge.")
        return Outcome("error", join_sentences(KEY_ADVICE[code], guidance), **fields)
    if job_created:
        message = join_sentences(
            (
                f"Job {job_id} was created, but the result could not be retrieved. {detail}"
                if ENGLISH
                else f"任务 {job_id} 已经创建，但这次没能取回结果：{detail}"
            ),
            (
                f"Run {command} to retrieve it without another charge. Resubmitting creates another billable job."
                if ENGLISH
                else f"运行 {command} 可以再取一次，不会重复扣费；重新提交会新建任务并再次扣费。"
            ),
        )
        return Outcome("error", message, **fields)
    if not job_id and not error.create_refused:
        if code == "MODEIO_REQUEST_FAILED":
            message = (
                f"Unable to reach {base_url}. Submission is unconfirmed. {check_network(base_url)} and allow network access for this command. {UNKNOWN_SUBMISSION}"
                if ENGLISH
                else f"连不上 ModeIO API（{base_url}），这次是否已经提交无法确定。{check_network(base_url)}；"
                f"在沙箱里运行时（例如 Codex），需要允许这条命令访问网络。{UNKNOWN_SUBMISSION}"
            )
        else:
            message = join_sentences(
                (f"Submission error ({code}). {detail}" if ENGLISH else f"提交时出错（{code}）：{detail}"),
                (
                    f"Submission is unconfirmed. {UNKNOWN_SUBMISSION}"
                    if ENGLISH
                    else f"这次是否已经提交无法确定。{UNKNOWN_SUBMISSION}"
                ),
            )
        return Outcome("error", message, **fields)
    if code == "UNSUPPORTED_FILE" and not job:
        message = f"ModeIO {SUPPORTED}。{UNSUPPORTED_ADVICE}"
    elif code == "PAYLOAD_TOO_LARGE":
        message = join_sentences(
            detail, localized("可以把内容拆成几份分别脱敏。", "Split the input into smaller parts.")
        )
    elif job.get("status") == "unsupported":
        message = join_sentences(
            (f"ModeIO could not process this file. {detail}" if ENGLISH else f"ModeIO 无法处理这个文件：{detail}"),
            localized("没有生成脱敏副本。", "No redacted copy was created."),
        )
    elif code == "QUEUE_TIMEOUT":
        message = localized(
            "ModeIO 这次没能及时处理，没有生成脱敏副本。可以再运行一次，会新建一个任务并按新任务计费。",
            "Processing timed out. No redacted copy was created. Retrying creates a new billable job.",
        )
    elif code == "INSUFFICIENT_BALANCE" and job.get("status") == "failed":
        message = join_sentences(
            (f"ModeIO did not process the file. {detail}" if ENGLISH else f"ModeIO 没有处理这个文件：{detail}"),
            localized(
                "这次没有扣费。可以在 ModeIO 控制台充值后重新运行同一条命令。",
                "No charge. Add credit in the ModeIO console and run the same command again.",
            ),
        )
    elif job.get("status") == "failed":
        message = join_sentences(
            (
                f"Processing failed. No redacted copy was created. {detail}"
                if ENGLISH
                else f"ModeIO 处理失败，没有生成脱敏副本：{detail}"
            ),
            (
                f"Retrying creates a new billable job. If the problem persists, send request ID {job.get('request_id')} to ModeIO support."
                if ENGLISH
                else f"可以再试一次（会新建一个任务并按新任务计费）；仍然失败时，把请求编号 {job.get('request_id')} 发给 ModeIO 支持。"
            ),
        )
    elif code == "INSUFFICIENT_BALANCE":
        message = localized(
            "ModeIO 账户余额不足，这次没有提交，也没有扣费。请在 ModeIO 控制台充值后再试。",
            "Insufficient balance. Nothing was submitted or charged. Add credit in the ModeIO console and try again.",
        )
    elif code == "FORBIDDEN":
        message = localized(
            "账户策略或 API Key 权限不允许这项服务。请先在 ModeIO 控制台核对权限。",
            "Check the account policy and API key permissions in the ModeIO console.",
        )
    elif code == "ACCOUNT_NOT_ACTIVE":
        message = localized(
            "ModeIO 账户当前不可用。请联系 ModeIO 支持。", "The account is unavailable. Contact ModeIO support."
        )
    elif code in BUSY_CODES:
        message = join_sentences(
            (
                f"ModeIO is not accepting new jobs at the moment. {detail}"
                if ENGLISH
                else f"ModeIO 暂时不能接收新任务：{detail}"
            ),
            localized(
                "这次没有提交，也没有扣费；等一两分钟再运行同一条命令。",
                "Nothing was submitted or charged. Run the same command in a minute or two.",
            ),
        )
    elif code == "VALIDATION_FAILED":
        message = f"ModeIO rejected the request. {detail}" if ENGLISH else f"ModeIO 拒绝了这次请求：{detail}"
    else:
        request = (
            (
                f"send request ID {job.get('request_id')} to ModeIO support"
                if ENGLISH
                else f"把请求编号 {job.get('request_id')} 发给 ModeIO 支持"
            )
            if job.get("request_id")
            else localized("联系 ModeIO 支持", "contact ModeIO support")
        )
        message = join_sentences(
            (
                f"ModeIO rejected the request ({code}). {detail}"
                if ENGLISH
                else f"ModeIO 拒绝了这次请求（{code}）：{detail}"
            ),
            (f"If the problem persists, {request}." if ENGLISH else f"仍然无法处理时{request}。"),
        )
    return Outcome("error", message, **fields)


def sync_failure(error: ModeIOApiError, base_url: str, action: str) -> Outcome:
    """A synchronous request has no job: say there is no result, and whether it was charged as far as is known.

    A Problem from the API means it refused or failed the request, which the contract never charges.
    """
    code, detail = error.code, error.detail
    fields: dict[str, Any] = {
        "code": code,
        "detail": detail,
        "http_status": error.status_code,
        **pick(error.problem, "request_id"),
    }
    if error.status_code == 401:
        return setup_required(
            localized(
                "ModeIO 不接受这个 API Key（可能输错、已删除或已停用）。",
                "ModeIO rejected this key. It may be incorrect, deleted or disabled.",
            ),
            **fields,
        )
    if not error.api_problem:
        if code == "MODEIO_REQUEST_FAILED":
            reason = (
                f"Unable to reach {base_url}. {check_network(base_url)} and allow network access for this command."
                if ENGLISH
                else f"连不上 ModeIO API（{base_url}）。{check_network(base_url)}；"
                "在沙箱里运行时（例如 Codex），需要允许这条命令访问网络。"
            )
        else:
            reason = (
                f"ModeIO response error ({code}). {detail}" if ENGLISH else f"ModeIO 的响应出错（{code}）：{detail}"
            )
        unknown_charge = (
            f"No {action} result was received. Check Usage in the ModeIO console for a possible charge. A successful retry is billed separately."
            if ENGLISH
            else f"这次没有拿到{action}结果，ModeIO 是否已经处理并扣费无法确定，可以在 ModeIO 控制台的「用量」页面查看。"
            f"再运行一次会重新{action}，成功时按这一次扣费。"
        )
        return Outcome("error", join_sentences(reason, unknown_charge), **fields)
    if code in KEY_ADVICE:
        message = join_sentences(localized("这次没有扣费。", "No charge."), KEY_ADVICE[code])
    elif code == "INSUFFICIENT_BALANCE":
        message = localized(
            "ModeIO 账户余额不足，这次没有扣费。请在 ModeIO 控制台充值后再试。",
            "Insufficient balance. No charge. Add credit in the ModeIO console and try again.",
        )
    elif code == "FORBIDDEN":
        message = localized(
            "账户策略或 API Key 权限不允许这项服务。请先在 ModeIO 控制台核对权限。",
            "Check the account policy and API key permissions in the ModeIO console.",
        )
    elif code == "ACCOUNT_NOT_ACTIVE":
        message = localized(
            "ModeIO 账户当前不可用，这次没有扣费。请联系 ModeIO 支持。",
            "The account is unavailable. No charge. Contact ModeIO support.",
        )
    elif code in BUSY_CODES:
        message = join_sentences(
            (f"ModeIO is busy. {detail}" if ENGLISH else f"ModeIO 暂时繁忙：{detail}"),
            localized(
                "这次没有扣费；等一两分钟再运行同一条命令。", "No charge. Run the same command in a minute or two."
            ),
        )
    elif code in {"VALIDATION_FAILED", "PAYLOAD_TOO_LARGE"}:
        message = join_sentences(
            (f"ModeIO rejected the request. {detail}" if ENGLISH else f"ModeIO 拒绝了这次请求：{detail}"),
            localized("这次没有扣费。", "No charge."),
        )
    elif code == "MODEL_OUTPUT_INVALID":
        message = join_sentences(
            (
                f"ModeIO could not produce a valid {action} result. {detail}"
                if ENGLISH
                else f"ModeIO 没能生成有效的{action}结果：{detail}"
            ),
            localized("这次没有扣费，可调整表述后再试。", "No charge. Revise the input and try again."),
        )
    elif code == "MODEL_TIMEOUT":
        message = join_sentences(
            (f"The {action} request timed out. {detail}" if ENGLISH else f"ModeIO {action}超时：{detail}"),
            localized("这次没有扣费，请稍后再试。", "No charge. Try again later."),
        )
    else:
        request = (
            (
                f"send request ID {fields['request_id']} to ModeIO support"
                if ENGLISH
                else f"把请求编号 {fields['request_id']} 发给 ModeIO 支持"
            )
            if fields.get("request_id")
            else localized("联系 ModeIO 支持", "contact ModeIO support")
        )
        message = join_sentences(
            (
                f"ModeIO could not complete the {action} request ({code}). {detail}"
                if ENGLISH
                else f"ModeIO 这次没能完成{action}（{code}）：{detail}"
            ),
            (
                f"No charge. Try again. If the problem persists, {request}."
                if ENGLISH
                else f"这次没有扣费，可以再运行一次；仍然失败时{request}。"
            ),
        )
    return Outcome("error", message, **fields)


def read_text(stdin: Any) -> str:
    raw = stdin.buffer.read() if hasattr(stdin, "buffer") else stdin.read()
    text = raw.decode("utf-8", errors="strict") if isinstance(raw, bytes) else str(raw)
    if not text.strip():
        raise Outcome(
            "error",
            localized("没有收到要脱敏的文字。把文字经标准输入传给脚本。", "Provide the text through standard input."),
            code="EMPTY_INPUT",
        )
    return text


def policy_from(
    categories: list[str] | None,
    custom_terms: list[str] | None,
    include_linked_regions: bool | None = None,
) -> dict[str, Any] | None:
    policy: dict[str, Any] = {}
    if categories is not None:
        policy["enabled_categories"] = categories
    if include_linked_regions is not None:
        policy["include_linked_regions"] = include_linked_regions
    terms = [term.strip() for term in custom_terms or [] if term.strip()]
    if terms:
        policy["custom_terms"] = list(dict.fromkeys(terms))
    return policy or None


def redact(
    source: str,
    *,
    output_dir: Path | None = None,
    output_format: str | None = None,
    style: str | None = None,
    detect: bool = False,
    categories: list[str] | None = None,
    include_linked_regions: bool | None = None,
    custom_terms: list[str] | None = None,
    resume_job_id: str | None = None,
    stdin: Any = None,
    environ: Mapping[str, str] = os.environ,
    credentials: Path | None = None,
    transport: Any | None = None,
    sleeper: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    wait_seconds: int = WAIT_SECONDS,
) -> dict[str, Any]:
    """Scan or redact the file ``source``, or stdin text when ``source`` is "-", or continue ``resume_job_id`` without submitting.

    Text up to ``MAX_SYNC_TEXT_CHARS`` is handled in one request. Only redaction can submit longer text as a .txt job.
    """
    is_text = source == "-"
    input_path = Path(source)
    if detect and (not is_text or style or resume_job_id):
        message = localized(
            "--detect 只用于从标准输入检测文字，不能指定 --style 或恢复任务。检测文件请用 --output-format json。",
            "Use --detect only for text from standard input, without --style or --resume. For files, use --output-format json.",
        )
        raise Outcome("error", message, code="INVALID_ARGUMENTS")
    if is_text and output_format:
        message = localized(
            "--output-format 只用于文件。检测粘贴的文字请用 --detect。",
            "Use --output-format only with files. Use --detect for pasted text.",
        )
        raise Outcome("error", message, code="INVALID_ARGUMENTS")
    mime_type = None if is_text or resume_job_id else classify_input(input_path)
    text = None if not is_text or resume_job_id else read_text(stdin if stdin is not None else sys.stdin)
    api_key, base_url = load_config(environ, credentials)
    client = ModeIOClient(base_url, api_key, transport=transport, sleeper=sleeper, clock=clock)
    operation = client.start_operation(wait_seconds)
    policy = policy_from(categories, custom_terms, include_linked_regions)
    if detect and text is not None:
        if len(text) > MAX_SYNC_TEXT_CHARS:
            message = localized(
                "同步检测最多支持 15,000 个字符。请保存为 .txt 文件并指定 --output-format json。",
                "For more than 15,000 characters, save the text as a .txt file and use --output-format json.",
            )
            raise Outcome("error", message, code="PAYLOAD_TOO_LARGE")
        try:
            report = client.detect_text(text, operation=operation, policy=policy)
        except ModeIOApiError as error:
            raise sync_failure(error, base_url, localized("检测", "detection")) from error
        message = (
            f"Matches found: {len(report['findings'])}. The original text is unchanged. {billing_sentence(report)}"
            if ENGLISH
            else f"检测到 {len(report['findings'])} 处命中。原文未修改。{billing_sentence(report)}"
        )
        return Outcome("completed", message, **report).output
    if text is not None and len(text) <= MAX_SYNC_TEXT_CHARS:
        try:
            result = client.redact_text(text, operation=operation, policy=policy, redaction_style=style)
        except ModeIOApiError as error:
            raise sync_failure(error, base_url, localized("脱敏", "redaction")) from error
        fields = pick(
            result, "request_id", "redaction_count", "detected_categories", "category_counts", "usage", "billing"
        )
        return completed_text(result["text"], result, fields, output_dir or Path.cwd())
    try:
        if resume_job_id:
            job = client.get_job(resume_job_id, operation, {"job_id": resume_job_id})
        else:
            if text is not None:
                content, filename, mime_type = text.encode("utf-8"), TEXT_FILE_NAME, "text/plain"
            else:
                content, filename = input_path.read_bytes(), input_path.name
            job = client.create_file(
                content,
                filename,
                mime_type,
                idempotency_key=generate_idempotency_key("agent-skill"),
                operation=operation,
                metadata={"source": "agent_skill"},
                policy=policy,
                redaction_style=style,
                output_format=output_format,
            )
        result = client.complete(job, operation)
    except ModeIOApiError as error:
        raise failure(error, base_url, lambda job_id: resume_command(source, output_dir, job_id)) from error
    if isinstance(result, WaitTimeout):
        fields = pick(result.job, "job_id", "retry_after_seconds")
        command = resume_command(source, output_dir, str(result.job.get("job_id")))
        raise Outcome(
            "pending",
            localized("还在处理中，稍后继续取结果。", "Processing continues. Retrieve the result later."),
            job_status=result.job.get("status"),
            resume_command=command,
            **fields,
        )
    if is_text:
        return completed_text(
            result.content.decode("utf-8"), result.job, job_fields(result.job), output_dir or Path.cwd()
        )
    return completed_file(result, input_path, output_dir or input_path.parent)


def _read_stdin_text(stdin: Any) -> str:
    raw = stdin.buffer.read() if hasattr(stdin, "buffer") else stdin.read()
    return raw.decode("utf-8", errors="strict") if isinstance(raw, bytes) else str(raw)


def _assessment_payload(
    *,
    query: str | None,
    context: str | None,
    json_stdin: bool,
    extra: Mapping[str, Any],
    stdin: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    if json_stdin:
        raw = _read_stdin_text(stdin)
        try:
            parsed = json.loads(raw)
        except ValueError as error:
            raise Outcome(
                "error",
                localized("标准输入不是合法的 JSON 对象。", "Provide a valid JSON object through standard input."),
                code="INVALID_ARGUMENTS",
            ) from error
        if not isinstance(parsed, dict):
            raise Outcome(
                "error",
                localized("标准输入必须是 JSON 对象。", "Standard input must be a JSON object."),
                code="INVALID_ARGUMENTS",
            )
        payload.update(parsed)
    if query == "-":
        payload["query"] = _read_stdin_text(stdin)
    elif query is not None:
        payload["query"] = query
    if context is not None:
        payload["context"] = context
    for key, value in extra.items():
        if value is not None:
            payload[key] = value
    if not isinstance(payload.get("query"), str) or not payload["query"].strip():
        raise Outcome(
            "error",
            localized(
                "缺少评估内容（query）。用 --query 传入，或用 --query - / --json-stdin 经标准输入传入。",
                "Provide query with --query, or use --query - or --json-stdin for standard input.",
            ),
            code="EMPTY_INPUT",
        )
    return payload


def _compliance_user_message(result: Mapping[str, Any]) -> str:
    status = str(result.get("status") or "")
    if status == "ok" and isinstance(result.get("assessment"), Mapping):
        assessment = result["assessment"]
        score = assessment.get("score")
        summary = str(assessment.get("summary") or "")
        head = (
            (f"Compliance score: {score}/100. {summary}" if ENGLISH else f"合规评估完成（评分 {score}/100）。{summary}")
            if score is not None
            else (f"Compliance assessment complete. {summary}" if ENGLISH else f"合规评估完成。{summary}")
        )
        return join_sentences(head, COMPLIANCE_DISCLAIMER)
    prompt = str(result.get("prompt") or "")
    if status == "use_other" and isinstance(result.get("suggested"), Mapping):
        endpoint = str(result["suggested"].get("endpoint") or "")
        target = ASSESSMENT_ENDPOINT_TO_SKILL.get(endpoint, endpoint)
        return join_sentences(prompt, (f"Use {target} instead." if ENGLISH else f"建议改用 {target}。"))
    return prompt or (f"Compliance assessment status: {status}." if ENGLISH else f"合规评估返回状态 {status}。")


def assess(
    assessment_id: str,
    *,
    query: str | None = None,
    context: str | None = None,
    jurisdiction: str | None = None,
    law: str | None = None,
    origin: str | None = None,
    destination: str | None = None,
    confirmed: bool = False,
    json_stdin: bool = False,
    stdin: Any = None,
    environ: Mapping[str, str] = os.environ,
    credentials: Path | None = None,
    transport: Any | None = None,
    sleeper: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    wait_seconds: int = WAIT_SECONDS,
) -> dict[str, Any]:
    """Call one of the four synchronous assessment endpoints."""
    extra: dict[str, Any] = {}
    if assessment_id.startswith("compliance-"):
        for key, value in (
            ("jurisdiction", jurisdiction),
            ("law", law),
            ("origin", origin),
            ("destination", destination),
        ):
            if value is not None:
                extra[key] = value
        if confirmed:
            extra["confirmed"] = True
    payload = _assessment_payload(
        query=query,
        context=context,
        json_stdin=json_stdin,
        extra=extra,
        stdin=stdin if stdin is not None else sys.stdin,
    )
    api_key, base_url = load_config(environ, credentials)
    client = ModeIOClient(base_url, api_key, transport=transport, sleeper=sleeper, clock=clock)
    operation = client.start_operation(wait_seconds)
    try:
        output = client.assess(assessment_id, payload, operation=operation)
    except ModeIOApiError as error:
        raise sync_failure(error, base_url, localized("评估", "assessment")) from error
    result = output.result
    if assessment_id.startswith("compliance-"):
        message = join_sentences(_compliance_user_message(result), billing_sentence(result))
        return Outcome(
            "completed",
            message,
            assessment_id=assessment_id,
            assessment_status=result.get("status"),
            request_id=output.request_id or None,
            **pick(result, "usage", "billing"),
            result=result,
        ).output
    verdict = str(result.get("verdict") or "")
    reason = str(result.get("reason") or "")
    message = join_sentences(
        join_sentences(
            (f"Safety verdict: {verdict}. {reason}" if ENGLISH else f"安全评估结论：{verdict}。{reason}"),
            SAFETY_DISCLAIMER,
        ),
        billing_sentence(result),
    )
    return Outcome(
        "completed",
        message,
        assessment_id=assessment_id,
        assessment_status=result.get("status"),
        verdict=verdict,
        request_id=output.request_id or None,
        **pick(result, "usage", "billing"),
        result=result,
    ).output


def setup(
    *,
    key_from_stdin: bool = False,
    stdin: Any = None,
    environ: Mapping[str, str] = os.environ,
    credentials: Path | None = None,
    transport: Any | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Check the key with ModeIO, then save it."""
    stdin = stdin if stdin is not None else sys.stdin
    base_url = api_base_url(environ)
    path = credentials or credentials_path(base_url)
    api_key = ""
    if key_from_stdin:
        api_key = stdin.read()
    elif stdin is not None and stdin.isatty():
        api_key = getpass.getpass(localized("API Key（输入不显示）：", "API key (hidden):"))
    api_key = api_key.strip()
    if not api_key:
        raise setup_required(localized("没有收到要保存的 API Key。", "Enter an API key to save."))
    client = ModeIOClient(base_url, api_key, transport=transport, clock=clock)
    try:
        client.check_credentials(client.start_operation(SETUP_WAIT_SECONDS))
    except ModeIOApiError as error:
        if error.code == "NOT_A_MODEIO_API":
            if base_url == DEFAULT_BASE_URL:
                message = (
                    f"The jobs endpoint is unavailable at {base_url}. Download the current Skill from the ModeIO documentation."
                    if ENGLISH
                    else f"{base_url} 下没有 ModeIO 的任务接口，这个安装包可能已经过期：请到 ModeIO 文档的 Skill 页面重新下载。"
                )
            else:
                message = (
                    f"No jobs endpoint was found at {base_url}. Set {BASE_URL_ENV} to the base URL without /v1 or other paths."
                    if ENGLISH
                    else f"环境变量 {BASE_URL_ENV} 的地址 {base_url} 下没有 ModeIO 的任务接口：只填到域名，不要带 /v1 或其他路径。"
                )
            raise Outcome(
                "error", message, code=error.code, detail=error.detail, http_status=error.status_code
            ) from error
        if error.status_code == 429 or (error.status_code or 0) >= 500:
            message = localized(
                "ModeIO 暂时繁忙，没能完成验证，API Key 没有保存。请稍后再运行 setup。",
                "ModeIO is busy. The key was not saved. Try setup again later.",
            )
            raise Outcome(
                "error", message, code=error.code, detail=error.detail, http_status=error.status_code
            ) from error
        raise failure(error, base_url) from error
    try:
        write_credentials(path, api_key)
    except OSError as error:
        message = (
            f"The key is valid, but could not be saved to {path}. {error.strerror or error}. You can set {API_KEY_ENV} instead."
            if ENGLISH
            else f"API Key 可以使用，但保存到 {path} 失败：{error.strerror or error}。"
            f"也可以改为设置环境变量 {API_KEY_ENV}。"
        )
        raise Outcome("error", message, code="LOCAL_IO_ERROR") from error
    note = (
        (
            f"The environment variable {API_KEY_ENV} takes precedence over the saved key."
            if ENGLISH
            else f"注意：环境变量 {API_KEY_ENV} 已设置，运行时优先于保存的 Key。"
        )
        if environ.get(API_KEY_ENV, "").strip()
        else ""
    )
    return Outcome(
        "saved",
        (
            f"API key verified and saved. Available services depend on account policy and key permissions. {note}"
            if ENGLISH
            else f"API Key 已验证并保存。可使用的功能取决于账户策略和密钥权限。{note}"
        ),
        credentials_path=str(path),
    ).output


def category_list(value: str) -> list[str]:
    names = [name.strip() for name in value.split(",") if name.strip()]
    unknown = [name for name in names if name not in BUILT_IN_CATEGORIES]
    if unknown or not names:
        raise argparse.ArgumentTypeError(
            (
                f"Available categories: {', '.join(BUILT_IN_CATEGORIES)}"
                if ENGLISH
                else f"可选类别：{', '.join(BUILT_IN_CATEGORIES)}"
            )
        )
    return list(dict.fromkeys(names))


class JsonArgumentParser(argparse.ArgumentParser):
    """Usage errors are printed as the same one-line JSON as every other outcome."""

    def error(self, message: str) -> None:  # type: ignore[override]
        output = {
            "status": "error",
            "code": "INVALID_ARGUMENTS",
            "user_message": (
                f"Invalid arguments. {message}. Run --help for usage."
                if ENGLISH
                else f"命令参数有误：{message}。运行 --help 查看用法。"
            ),
        }
        sys.stdout.write(json.dumps(output, ensure_ascii=False) + "\n")
        raise SystemExit(EXIT_CODES["error"])


def build_parser() -> argparse.ArgumentParser:
    parser = JsonArgumentParser(
        description=localized(
            "ModeIO CLI 提供检测、脱敏、合规评估与安全评估。每次运行打印一个 JSON；status 是下一步，user_message 是要告诉用户的话。",
            "Detect or redact sensitive data and assess compliance or safety. Each command prints one JSON object. Use status to decide what to do next and user_message to inform the user.",
        ),
        epilog=localized(
            "退出码：0 completed 或 saved，1 error，2 setup_required，3 pending。",
            "Exit codes: 0 completed or saved, 1 error, 2 setup_required, 3 pending.",
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True)

    redact_parser = commands.add_parser(
        "redact",
        help=localized("检测或脱敏一个文件或一段文字", "Detect or redact sensitive data in a file or text"),
        description=(
            localized(
                "检测或脱敏本地文件，或从标准输入读取文字。文件副本保存为 <名称>.redacted.<扩展名>，"
                "检测报告保存为 <名称>.detections.json。原文件不变，重名时自动编号。",
                "Process a file or read text from standard input. Redacted copies use <name>.redacted.<extension> and detection reports use <name>.detections.json. Existing files are preserved. Duplicate names are numbered.",
            )
        ),
    )
    redact_parser.add_argument(
        "source",
        metavar=localized("文件|-", "FILE|-"),
        help=localized(
            ".txt、.md、.docx、.pptx、.pdf、.png、.jpg/.jpeg、.webp、.csv 或 .xlsx 文件，不超过 10 MB；传 - 表示从标准输入读取文字",
            "A .txt, .md, .docx, .pptx, .pdf, .png, .jpg, .jpeg, .webp, .csv or .xlsx file up to 10 MB. Use - for standard input",
        ),
    )
    redact_parser.add_argument(
        "--detect",
        action="store_true",
        help=localized(
            "仅检测标准输入的文字，返回类别和字符位置",
            "Detect only and return categories and character offsets in the supplied text",
        ),
    )
    redact_parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help=localized("副本保存目录，默认是原文件所在目录", "Output directory. Defaults to the source directory"),
    )
    redact_parser.add_argument(
        "--output-format",
        choices=OUTPUT_FORMATS,
        default=None,
        help=(
            localized(
                ".docx/.pptx/.pdf 默认 markdown，图片默认 image。四者均可选 markdown、pdf、pptx 或 json，按页计费。"
                ".txt/.md 保留原格式，也可选 json。json 仅生成检测报告。"
                ".csv 可选 csv（默认）或 markdown，.xlsx 可选 markdown（默认）或 xlsx。",
                "Word, slide and PDF files default to markdown, and images to image. These inputs also accept markdown, pdf, pptx or json and are billed per page. TXT and Markdown retain their format or accept json. Use json for a detection report only. CSV accepts csv (default) or markdown. XLSX accepts markdown (default) or xlsx.",
            )
        ),
    )
    redact_parser.add_argument(
        "--categories",
        type=category_list,
        default=None,
        help=(
            f"Comma-separated category IDs. Leave blank for the default scope. Choices: {','.join(BUILT_IN_CATEGORIES)}"
            if ENGLISH
            else f"只匹配这些类别，逗号分隔：{','.join(BUILT_IN_CATEGORIES)}；留空使用默认范围"
        ),
    )
    redact_parser.add_argument(
        "--include-linked-regions",
        action=argparse.BooleanOptionalAction,
        default=None,
        help=localized("同时选择同址地区，需选择 street_address", "Include linked regions. Requires street_address"),
    )
    redact_parser.add_argument(
        "--custom-term",
        action="append",
        default=None,
        metavar=localized("词条", "TERM"),
        help=localized(
            "额外匹配的词，比如项目代号，可重复",
            "Extra term to match, such as a project code. Repeat for multiple terms",
        ),
    )
    redact_parser.add_argument(
        "--style",
        choices=("block", "label"),
        default=None,
        help=localized(
            "block（默认）把命中内容换成黑块；label 换成 [REDACTED:类别]，适用于文字、Markdown、CSV 和 XLSX 输出，不能与 pdf、pptx、image 或 json 一起用",
            "Use block (default) for black blocks or label for [REDACTED:category]. Labels work with text, Markdown, CSV and XLSX only",
        ),
    )
    redact_parser.add_argument(
        "--resume",
        metavar="JOB_ID",
        default=None,
        help=localized("继续等待并取回已提交的任务，不重新提交", "Retrieve a submitted job without submitting again"),
    )

    compliance_parser = commands.add_parser(
        "compliance",
        help=localized("单一法域或跨境合规评估", "Assess compliance in a single jurisdiction or across borders"),
        description=localized(
            "调用 ModeIO 单一法域合规（local）或跨境合规（cross-border）同步评估接口。",
            "Call the single-jurisdiction (local) or cross-border compliance endpoint.",
        ),
    )
    compliance_parser.add_argument(
        "scope",
        choices=("local", "cross-border"),
        help=localized("评估类型：local 或 cross-border", "Assessment type: local or cross-border"),
    )
    compliance_parser.add_argument(
        "--query",
        default=None,
        help=localized(
            "业务场景描述（最多 8,000 字符）；传 - 表示从标准输入读取",
            "Business scenario, up to 8,000 characters. Use - for standard input",
        ),
    )
    compliance_parser.add_argument(
        "--context",
        default=None,
        help=localized("可选补充背景（最多 2,000 字符）", "Optional context, up to 2,000 characters"),
    )
    compliance_parser.add_argument(
        "--jurisdiction",
        default=None,
        help=localized("适用的国家或地区（最多 100 字符）", "Country or region, up to 100 characters"),
    )
    compliance_parser.add_argument(
        "--law", default=None, help=localized("具体法规名称（最多 150 字符）", "Law, up to 150 characters")
    )
    compliance_parser.add_argument(
        "--origin",
        default=None,
        help=localized("跨境传输发送地（最多 100 字符）", "Origin of the transfer, up to 100 characters"),
    )
    compliance_parser.add_argument(
        "--destination",
        default=None,
        help=localized("跨境传输接收地（最多 100 字符）", "Destination of the transfer, up to 100 characters"),
    )
    compliance_parser.add_argument(
        "--confirmed",
        action="store_true",
        help=localized("确认 needs_confirm 的推断范围后重新提交", "Confirm the scope suggested in needs_confirm"),
    )
    compliance_parser.add_argument(
        "--json-stdin",
        action="store_true",
        help=localized(
            "从标准输入读取完整 JSON 请求体（适用于 resubmit）",
            "Read the complete JSON request from standard input, including a resubmit object",
        ),
    )

    safety_parser = commands.add_parser(
        "safety",
        help=localized("内容安全或指令安全评估", "Assess content or instruction safety"),
        description=localized(
            "调用 ModeIO 内容安全（content）或指令安全（instruction）同步评估接口。",
            "Assess content or check an agent instruction.",
        ),
    )
    safety_parser.add_argument(
        "kind",
        choices=("content", "instruction"),
        help=localized("评估类型：content 或 instruction", "Assessment type: content or instruction"),
    )
    safety_parser.add_argument(
        "--query",
        default=None,
        help=localized(
            "待评估文本或指令（最多 8,000 字符）；传 - 表示从标准输入读取",
            "Text or instruction, up to 8,000 characters. Use - for standard input",
        ),
    )
    safety_parser.add_argument(
        "--context",
        default=None,
        help=localized(
            "业务语境或 Agent 任务边界（最多 2,000 字符）",
            "Business context or agent permissions, up to 2,000 characters",
        ),
    )
    safety_parser.add_argument(
        "--json-stdin",
        action="store_true",
        help=localized("从标准输入读取完整 JSON 请求体", "Read the complete JSON request from standard input"),
    )

    setup_parser = commands.add_parser(
        "setup",
        help=localized("验证并保存 API Key", "Verify and save an API key"),
        description=(
            f"Verify the key and save it to ~/.modeio/cn.json with access restricted to your user. Run setup in your own terminal to keep the key out of chat. Use --key-stdin only for input through standard input. {API_KEY_ENV} takes precedence over the saved key."
            if ENGLISH
            else "向 ModeIO 验证 API Key，通过后保存到 ~/.modeio/cn.json（仅本人可读）。"
            "用户在自己的终端里直接运行时提示输入，Key 不经过对话；--key-stdin 只用于用户选择在对话里提供 Key 的情况。"
            f"环境变量 {API_KEY_ENV} 优先于保存的 Key。"
        ),
    )
    setup_parser.add_argument(
        "--key-stdin",
        action="store_true",
        help=localized("从标准输入读取 API Key", "Read the API key from standard input"),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "setup":
            output = setup(key_from_stdin=args.key_stdin)
        elif args.command == "compliance":
            output = assess(
                f"compliance-{args.scope}",
                query=args.query,
                context=args.context,
                jurisdiction=args.jurisdiction,
                law=args.law,
                origin=args.origin,
                destination=args.destination,
                confirmed=args.confirmed,
                json_stdin=args.json_stdin,
            )
        elif args.command == "safety":
            output = assess(
                f"safety-{args.kind}",
                query=args.query,
                context=args.context,
                json_stdin=args.json_stdin,
            )
        else:
            output = redact(
                args.source,
                output_dir=args.output_dir,
                output_format=args.output_format,
                detect=args.detect,
                style=args.style,
                categories=args.categories,
                include_linked_regions=args.include_linked_regions,
                custom_terms=args.custom_term,
                resume_job_id=args.resume,
            )
    except Outcome as outcome:
        output = outcome.output
    except OSError as error:
        output = {
            "status": "error",
            "code": "LOCAL_IO_ERROR",
            "user_message": (
                f"Unable to read or write a local file. {error.strerror or error}"
                if ENGLISH
                else f"读写本地文件失败：{error.strerror or error}"
            ),
        }
    except UnicodeDecodeError:
        output = {
            "status": "error",
            "code": "INVALID_TEXT",
            "user_message": localized("传入的文字不是 UTF-8 编码。", "Input must be UTF-8 text."),
        }
    if args.command == "setup" and sys.stdout.isatty():
        # A person running setup in their own terminal reads a sentence, not JSON.
        sys.stdout.write(output["user_message"] + "\n")
    else:
        sys.stdout.write(json.dumps(output, ensure_ascii=False) + "\n")
    return EXIT_CODES[output["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
