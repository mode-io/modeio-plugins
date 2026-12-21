"""ModeIO Public API client shared by the Dify plugin and ModeIO Agent Skills.

The packaging scripts copy this module next to each adapter entry point, so every distributable
is standalone. The API contract is packages/contracts/openapi.yaml.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from http.client import HTTPException
import json
import os
import re
import secrets
import time
from pathlib import PurePath
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urljoin
from urllib.request import HTTPRedirectHandler, Request, build_opener

DEFAULT_BASE_URL = "https://112.74.87.169"
DEFAULT_DEADLINE_SECONDS = 270
REQUEST_TIMEOUT_SECONDS = 30
# The API waits up to 60 seconds for a synchronous text redaction or assessment; the client waits a little longer.
SYNC_REQUEST_TIMEOUT_SECONDS = 75
TEXT_REQUEST_TIMEOUT_SECONDS = SYNC_REQUEST_TIMEOUT_SECONDS
DEFAULT_POLL_INTERVAL_SECONDS = 2
MIN_POLL_INTERVAL_SECONDS = 1
MAX_POLL_INTERVAL_SECONDS = 10
CREATE_ATTEMPTS = 2
CREATE_RETRY_DELAY_SECONDS = 0.5
MAX_INPUT_BYTES = 10 * 1024 * 1024
MAX_OUTPUT_BYTES = 64 * 1024 * 1024
# The synchronous text endpoint takes at most this many Unicode code points; longer text goes in as TEXT_FILE_NAME.
MAX_SYNC_TEXT_CHARS = 15_000
TEXT_FILE_NAME = "text.txt"
READ_CHUNK_BYTES = 64 * 1024
RATE_LIMIT_CODE = "RATE_LIMIT_EXCEEDED"
# 按 Retry-After 等待后重试同一请求的响应：令牌桶限速（D050）与创建准入（D077），准入的三个只由 create 返回。
RETRY_AFTER_CODES: dict[int, frozenset[str]] = {
    429: frozenset({RATE_LIMIT_CODE, "ACTIVE_JOB_LIMIT_EXCEEDED"}),
    503: frozenset({"SERVICE_OVERLOADED", "SEMANTIC_DETECTION_UNAVAILABLE"}),
}
# 同步文字脱敏与四个评估：被拒绝或失败的请求不扣费，带 Retry-After 的限速、并发上限与繁忙等待后重发。
SYNC_RETRY_AFTER_CODES: dict[int, frozenset[str]] = {
    429: frozenset({RATE_LIMIT_CODE, "ACTIVE_REQUEST_LIMIT_EXCEEDED"}),
    503: frozenset({"SERVICE_OVERLOADED", "MODEL_UNAVAILABLE"}),
}
TEXT_RETRY_AFTER_CODES = SYNC_RETRY_AFTER_CODES
PENDING_STATUSES = frozenset({"queued", "processing"})
TERMINAL_STATUSES = frozenset({"completed", "failed", "unsupported", "expired"})
# Use the same language for local instructions and public API replies.
# Only the language tag goes on the wire, never the host locale.
_LOCALE = os.getenv("LC_ALL") or os.getenv("LC_MESSAGES") or os.getenv("LANG", "")
ENGLISH = bool(re.match(r"en(?:[_.@-]|$)", _LOCALE, re.IGNORECASE))


def localized(zh: str, en: str) -> str:
    return en if ENGLISH else zh


KEY_ADVICE = {
    "API_KEY_SPEND_LIMIT_EXCEEDED": localized(
        "请在 ModeIO 控制台的「API Keys」查看累计消费上限和处理中金额，剩余额度足够后再提交。",
        "Check the lifetime spend limit and pending charges under API keys. Submit again when enough is available.",
    ),
    "PROJECT_INACTIVE": localized(
        "请在 ModeIO 控制台核对项目状态，项目恢复后再调用。",
        "Check Projects in the ModeIO console and resume the project before calling the API again.",
    ),
}


# Generated category labels (npm run generate:redaction-categories).
BUILT_IN_LABELS = {
    "person_name": localized("姓名", "Person name"),
    "national_id": localized("国民身份号码", "National identity number"),
    "passport": localized("护照号", "Passport number"),
    "visa_number": localized("签证号", "Visa number"),
    "driving_license": localized("驾驶证号", "Driver’s license number"),
    "other_id": localized("其他个人证件号", "Other personal ID"),
    "birth_date": localized("出生日期", "Date of birth"),
    "age": localized("年龄", "Age"),
    "employee_id": localized("员工号", "Employee ID"),
    "student_id": localized("学号及校园卡号", "Student ID"),
    "customer_id": localized("客户及会员号", "Customer or membership number"),
    "mobile": localized("手机", "Mobile phone"),
    "landline": localized("固话、传真及热线", "Landline, fax or hotline"),
    "email": localized("电子邮箱", "Email"),
    "social_account": localized("社交账号", "Social handle"),
    "street_address": localized("详细地址", "Street address"),
    "region": localized("地区及片区", "Region or district"),
    "coordinates": localized("坐标", "Coordinates"),
    "postal_code": localized("邮编", "Postal code"),
    "private_org_name": localized("企业及其他机构", "Businesses and other organizations"),
    "public_org_name": localized("公共机构及学校", "Public bodies and schools"),
    "department": localized("具名内部部门", "Department or team"),
    "org_code": localized("机构登记及证券代码", "Registration or security code"),
    "tax_id": localized("税务编号", "Tax ID"),
    "card_number": localized("支付卡号", "Payment card number"),
    "bank_account": localized("银行账号", "Bank account number"),
    "iban": localized("国际银行账号", "IBAN"),
    "bank_code": localized("银行识别码", "Bank identifier"),
    "amount": localized("普通交易金额", "Transaction amount"),
    "salary": localized("工资及奖金", "Wages and bonuses"),
    "transaction_id": localized("交易流水号", "Transaction ID"),
    "insurance_policy_number": localized("商业保单号", "Insurance policy number"),
    "financial_account_id": localized("投资及托管账号", "Investment or custody account"),
    "other_income": localized("其他收入", "Other income"),
    "asset_value": localized("资产价值", "Asset value and net worth"),
    "license_plate": localized("车牌号", "License plate"),
    "vin": localized("车架号", "Vehicle identification number"),
    "title_number": localized("权属证书号", "Property title number"),
    "asset_id": localized("内部资产号", "Asset tag"),
    "contract_id": localized("合同号", "Contract ID"),
    "order_number": localized("订单号", "Order number"),
    "invoice_number": localized("发票号及代码", "Invoice number"),
    "ticket_id": localized("工单号", "Support ticket ID"),
    "tracking_number": localized("运单号", "Tracking number"),
    "project_code": localized("项目名称及代号", "Project name or code"),
    "internal_system": localized("具名业务系统及应用", "Named system or application"),
    "ip_address": localized("IP 地址", "IP address"),
    "domain": localized("独立域名", "Standalone domain"),
    "url": localized("完整网址", "URL"),
    "mac_address": localized("MAC 地址", "MAC address"),
    "device_serial": localized("设备序列号", "Device serial number"),
    "imei": localized("移动设备识别码", "IMEI"),
    "hostname": localized("内部主机名", "Internal hostname"),
    "password": localized("密码及 PIN", "Password or PIN"),
    "api_key": localized("接口密钥", "API key"),
    "token": localized("访问及会话令牌", "Access or session token"),
    "private_key": localized("私钥", "Private key"),
    "other_credential": localized("辅助认证凭据", "Other credentials"),
    "medical_record_number": localized("病历、住院及患者号", "Record, admission or patient number"),
    "insurance_number": localized("社会医保号", "Social health insurance number"),
    "diagnosis": localized("明确诊断", "Confirmed diagnosis"),
    "medication": localized("药名", "Medication"),
    "medical_result": localized("医疗检测结果", "Lab result"),
    "health_condition": localized("病史及健康状况", "Health status and history"),
    "minor_status": localized("明示未成年人身份", "Explicit minor status"),
    "ethnicity": localized("明示族裔", "Ethnicity"),
    "religion": localized("明示宗教信仰", "Religion"),
    "criminal_record": localized("刑事记录", "Criminal records"),
    "sanctions_status": localized("制裁状态", "Sanctions status"),
    "trust_name": localized("信托名称", "Trust name"),
    "trust_id": localized("信托编号", "Trust identifier"),
    "trust_party_role": localized("信托当事人及关系", "Trust party and role"),
    "trust_distribution": localized("信托分配条件", "Trust distributions"),
    "border_crossing": localized("出入境事实", "Border crossings"),
    "travel_itinerary": localized("具体出行计划及路线", "Travel itinerary"),
    "location_history": localized("实际行踪", "Actual whereabouts"),
}
BUILT_IN_CATEGORIES = tuple(BUILT_IN_LABELS)
# A job id that never exists: GET on it answers 404 for a valid key and 401 for an invalid one, creating nothing.
CREDENTIAL_PROBE_JOB_ID = "modeio-credential-check"
# File types a file job accepts, by extension; the API decides the type from the file name and MIME type.
FILE_TYPES: dict[str, str] = {
    "txt": "text/plain",
    "md": "text/markdown",
    "markdown": "text/markdown",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
# output_format of a file job (packages/contracts/redact-formats.json).
OUTPUT_FORMATS = ("markdown", "pptx", "json", "pdf", "image", "csv", "xlsx")

# Public assessment endpoints and limits (packages/contracts/capability-catalog.ts & openapi.yaml).
ASSESSMENT_PATHS: dict[str, str] = {
    "compliance-local": "v1/compliance/local",
    "compliance-cross-border": "v1/compliance/cross-border",
    "safety-content": "v1/safety/content",
    "safety-instruction": "v1/safety/instruction",
}
COMPLIANCE_ASSESSMENT_IDS = frozenset({"compliance-local", "compliance-cross-border"})
SAFETY_ASSESSMENT_IDS = frozenset({"safety-content", "safety-instruction"})
COMPLIANCE_STATUSES = frozenset({"ok", "needs_input", "needs_confirm", "use_other"})
SAFETY_VERDICTS = frozenset({"safe", "unsafe"})
ASSESSMENT_FIELD_MAX_CHARS: dict[str, int] = {
    "query": 8_000,
    "context": 2_000,
    "jurisdiction": 100,
    "law": 150,
    "origin": 100,
    "destination": 100,
}

Job = dict[str, Any]
Problem = dict[str, Any]


def make_problem(code: str, detail: str, status: int, request_id: str = "", retryable: bool = False) -> Problem:
    return {
        "type": "about:blank",
        "title": code.replace("_", " "),
        "status": status,
        "detail": detail,
        "code": code,
        "request_id": request_id,
        "retryable": retryable,
    }


def generate_idempotency_key(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(16)}"


def clamp_poll_interval(value: Any) -> int:
    try:
        interval = int(value)
    except (TypeError, ValueError):
        interval = DEFAULT_POLL_INTERVAL_SECONDS
    return min(MAX_POLL_INTERVAL_SECONDS, max(MIN_POLL_INTERVAL_SECONDS, interval))


def file_mime_type(
    filename: str | None = None, extension: str | None = None, mime_type: str | None = None
) -> str | None:
    """The MIME type to upload a supported file with, judged by extension first, then by MIME; ``None`` if unsupported."""
    normalized = (extension or "").strip().lower().lstrip(".")
    if not normalized and filename and "." in filename:
        normalized = filename.rsplit(".", 1)[1].lower()
    if normalized in FILE_TYPES:
        return FILE_TYPES[normalized]
    mime = (mime_type or "").split(";", 1)[0].strip().lower()
    return mime if mime in FILE_TYPES.values() else None


def redacted_name(input_name: str, output_file: Mapping[str, Any], marker: str = ".redacted") -> str:
    """The input name without its extension, ``marker``, then the output's extension from ``output_file.filename``.

    ``合同.docx`` becomes ``合同.redacted.md`` or ``合同.redacted.pdf``; ``notes.txt`` stays ``notes.redacted.txt``.
    """
    suffix = PurePath(str(output_file.get("filename") or "")).suffix
    if suffix == ".json":
        marker = marker.replace(".redacted", ".detections")
    return f"{PurePath(input_name).stem}{marker}{suffix}"


def pick(record: Mapping[str, Any], *fields: str) -> dict[str, Any]:
    return {field: record[field] for field in fields if field in record}


class ModeIOApiError(Exception):
    """A Problem-shaped failure; ``job`` carries the last known public job when one exists."""

    def __init__(self, problem: Problem, status_code: int | None = None, job: Mapping[str, Any] | None = None) -> None:
        self.problem = problem
        self.status_code = status_code
        self.job: Job = dict(job or {})
        super().__init__(f"{self.code}: {self.detail}")

    @property
    def code(self) -> str:
        return str(self.problem.get("code") or "")

    @property
    def detail(self) -> str:
        return str(self.problem.get("detail") or "")

    @property
    def create_refused(self) -> bool:
        """The API answered the create request with a refusal, so no job exists and nothing was charged.

        Network failures, timeouts, 5xx and unreadable 2xx answers leave it unknown whether a job was created.
        """
        if self.job.get("job_id") or self.status_code is None or self.code == "MODEIO_OPERATION_TIMEOUT":
            return False
        return 400 <= self.status_code < 500 or self.code in RETRY_AFTER_CODES[503]

    @property
    def api_problem(self) -> bool:
        """ModeIO answered with an error status and its own Problem: a synchronous request it refused or failed.

        The public contract charges a synchronous request only when it succeeds, so this one was not charged.
        Network failures, timeouts and answers without a Problem body leave the charge unknown.
        """
        if self.status_code is None or self.status_code < 400 or self.code == "MODEIO_OPERATION_TIMEOUT":
            return False
        return not self.code.startswith("HTTP_")


RedactApiError = ModeIOApiError


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes

    def header(self, name: str) -> str:
        return next((str(value) for key, value in self.headers.items() if key.lower() == name.lower()), "")


class Transport(Protocol):
    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout: float,
        max_body_bytes: int | None = None,
    ) -> HttpResponse: ...


class BodyTooLargeError(OSError):
    pass


class NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, request, file_pointer, code, message, headers, new_url):
        del request, file_pointer, code, message, headers, new_url
        return None


def read_response_body(response: Any, max_body_bytes: int | None) -> bytes:
    declared = response.headers.get("Content-Length") if response.headers else None
    if max_body_bytes is not None and declared is not None and declared.isdigit() and int(declared) > max_body_bytes:
        raise BodyTooLargeError("HTTP response body exceeds configured limit")
    chunks: list[bytes] = []
    total = 0
    while chunk := response.read(READ_CHUNK_BYTES):
        total += len(chunk)
        if max_body_bytes is not None and total > max_body_bytes:
            raise BodyTooLargeError("HTTP response body exceeds configured limit")
        chunks.append(chunk)
    return b"".join(chunks)


class UrllibTransport:
    """Standard-library transport. Redirects are never followed, so the Bearer key stays on the configured origin."""

    def __init__(self, opener: Any | None = None) -> None:
        self._opener = opener or build_opener(NoRedirectHandler())

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout: float,
        max_body_bytes: int | None = None,
    ) -> HttpResponse:
        request = Request(url, data=body, headers=dict(headers), method=method)
        try:
            with self._opener.open(request, timeout=timeout) as response:
                return HttpResponse(
                    response.status, dict(response.headers.items()), read_response_body(response, max_body_bytes)
                )
        except HTTPError as error:
            try:
                headers_out = dict(error.headers.items()) if error.headers else {}
                return HttpResponse(error.code, headers_out, read_response_body(error, max_body_bytes))
            except HTTPException as body_error:
                raise OSError(str(body_error)) from body_error
        except (URLError, HTTPException) as error:
            raise OSError(str(getattr(error, "reason", error))) from error


@dataclass(frozen=True)
class Operation:
    """Absolute deadline of one API call or create -> poll -> download run; never stored on the client."""

    deadline_at: float
    deadline_seconds: int


@dataclass(frozen=True)
class WaitTimeout:
    job: Job
    deadline_seconds: int


@dataclass(frozen=True)
class CompletedOutput:
    job: Job
    content: bytes
    output_file: dict[str, Any]


@dataclass(frozen=True)
class AssessmentOutput:
    """Synchronous assessment response body plus the ``X-Request-Id`` header."""

    assessment_id: str
    result: dict[str, Any]
    request_id: str


def decode_json(body: bytes) -> Any:
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None


def problem_from_response(response: HttpResponse) -> Problem:
    body = decode_json(response.body)
    if isinstance(body, dict) and isinstance(body.get("code"), str) and isinstance(body.get("detail"), str):
        return body
    return make_problem(
        f"HTTP_{response.status}",
        (f"ModeIO returned HTTP {response.status}." if ENGLISH else f"ModeIO API 返回 HTTP {response.status}。"),
        response.status,
        request_id=response.header("X-Request-Id"),
        retryable=response.status >= 500,
    )


def response_error(response: HttpResponse, job: Mapping[str, Any] | None = None) -> ModeIOApiError:
    return ModeIOApiError(problem_from_response(response), response.status, job)


def parse_json_object(response: HttpResponse, job: Mapping[str, Any] | None = None) -> Job:
    value = decode_json(response.body)
    if not isinstance(value, dict):
        request_id = response.header("X-Request-Id")
        problem = make_problem(
            "INVALID_JSON_RESPONSE",
            localized("ModeIO API 返回了无法解析的 JSON 对象。", "ModeIO did not return a valid JSON object."),
            502,
            request_id,
            retryable=True,
        )
        raise ModeIOApiError(problem, response.status, job)
    return value


def rate_limit_retry_after(
    response: HttpResponse,
    job: Mapping[str, Any] | None = None,
    retry_codes: Mapping[int, frozenset[str]] = RETRY_AFTER_CODES,
) -> int | None:
    """Seconds to wait for a valid ``retry_codes`` response; ``None`` for every other response."""
    codes = retry_codes.get(response.status)
    if codes is None:
        return None
    problem = problem_from_response(response)
    if problem.get("code") not in codes:
        return None
    retry_after = response.header("Retry-After").strip()
    if not re.fullmatch(r"[1-9][0-9]*", retry_after):
        detail = (
            f"The HTTP {response.status} response is missing a valid integer Retry-After value."
            if ENGLISH
            else f"ModeIO API 的 {response.status} 响应缺少合法的整数 Retry-After。"
        )
        request_id = str(problem.get("request_id") or response.header("X-Request-Id") or "")
        raise ModeIOApiError(make_problem("INVALID_RATE_LIMIT_RESPONSE", detail, 502, request_id), response.status, job)
    return int(retry_after)


def invalid_job(job: Mapping[str, Any], detail: str) -> ModeIOApiError:
    problem = make_problem("INVALID_JOB_RESPONSE", detail, 502, str(job.get("request_id") or ""), retryable=True)
    return ModeIOApiError(problem, None, job)


def terminal_problem(job: Mapping[str, Any]) -> Problem:
    """Public ``error`` of a failed, unsupported or expired job; synthesized from ``status`` when absent."""
    error = job.get("error")
    if isinstance(error, dict) and isinstance(error.get("code"), str) and isinstance(error.get("detail"), str):
        return error
    code = str(job.get("status") or "REDACTION_NOT_COMPLETED").upper()
    return make_problem(
        code,
        localized("Redaction job 进入终态，但没有可下载输出。", "The job ended without a downloadable result."),
        502,
        str(job.get("request_id") or ""),
    )


def multipart_body(
    boundary: str, request_payload: Mapping[str, Any], filename: str, mime_type: str, content: bytes
) -> bytes:
    safe_filename = filename.replace('"', "%22").replace("\r", "%0D").replace("\n", "%0A")
    request_json = json.dumps(request_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    separator = f"--{boundary}\r\n".encode("ascii")
    return b"".join(
        [
            separator,
            b'Content-Disposition: form-data; name="request"\r\n',
            b"Content-Type: application/json; charset=utf-8\r\n\r\n",
            request_json,
            b"\r\n",
            separator,
            f'Content-Disposition: form-data; name="file"; filename="{safe_filename}"\r\n'.encode("utf-8"),
            f"Content-Type: {mime_type}\r\n\r\n".encode("ascii"),
            content,
            b"\r\n",
            f"--{boundary}--\r\n".encode("ascii"),
        ]
    )


def _valid_detection_report(body: Mapping[str, Any]) -> bool:
    """Reject malformed positions or unexpected fields that could expose the source to the host."""
    if body.keys() != {
        "request_id",
        "policy",
        "findings",
        "offset_unit",
        "detected_categories",
        "category_counts",
        "usage",
        "billing",
    }:
        return False
    if body["offset_unit"] != "unicode_code_point" or not isinstance(body["findings"], list):
        return False
    policy = body["policy"]
    if not isinstance(policy, dict) or policy.keys() != {
        "source",
        "version",
        "enabled_categories",
        "custom_terms_count",
    }:
        return False
    for finding in body["findings"]:
        if not isinstance(finding, dict) or finding.keys() != {"category", "ranges"}:
            return False
        if not isinstance(finding["category"], str) or not isinstance(finding["ranges"], list) or not finding["ranges"]:
            return False
        for span in finding["ranges"]:
            if not isinstance(span, dict) or span.keys() != {"start", "end"}:
                return False
            start, end = span["start"], span["end"]
            if type(start) is not int or type(end) is not int or not 0 <= start < end:
                return False
    return True


def _validate_assessment_body(assessment_id: str, body: Mapping[str, Any], request_id: str, http_status: int) -> None:
    status = body.get("status")
    if assessment_id in COMPLIANCE_ASSESSMENT_IDS:
        if status not in COMPLIANCE_STATUSES:
            problem = make_problem(
                "INVALID_ASSESSMENT_RESPONSE",
                localized(
                    "ModeIO API 的合规评估响应缺少合法的 status。", "The compliance result is missing a valid status."
                ),
                502,
                request_id,
            )
            raise ModeIOApiError(problem, http_status)
        if status == "ok" and not isinstance(body.get("assessment"), dict):
            problem = make_problem(
                "INVALID_ASSESSMENT_RESPONSE",
                localized(
                    "ModeIO API 的合规评估响应缺少 assessment 对象。",
                    "The compliance result is missing the assessment object.",
                ),
                502,
                request_id,
            )
            raise ModeIOApiError(problem, http_status)
        return
    if assessment_id in SAFETY_ASSESSMENT_IDS:
        if status != "ok" or body.get("verdict") not in SAFETY_VERDICTS:
            problem = make_problem(
                "INVALID_ASSESSMENT_RESPONSE",
                localized(
                    "ModeIO API 的安全评估响应缺少合法的 verdict。", "The safety result is missing a valid verdict."
                ),
                502,
                request_id,
            )
            raise ModeIOApiError(problem, http_status)
        return
    raise ValueError(f"Unknown assessment_id: {assessment_id}")


class ModeIOClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        transport: Transport | None = None,
        sleeper: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        request_timeout_seconds: float = REQUEST_TIMEOUT_SECONDS,
    ) -> None:
        self._base_url = base_url.rstrip("/") + "/"
        self._api_key = api_key
        self._transport: Transport = transport or UrllibTransport()
        self._sleep = sleeper
        self._clock = clock
        self._request_timeout_seconds = request_timeout_seconds

    def start_operation(self, deadline_seconds: int = DEFAULT_DEADLINE_SECONDS) -> Operation:
        return Operation(deadline_at=self._clock() + deadline_seconds, deadline_seconds=deadline_seconds)

    def create_file(
        self,
        content: bytes,
        filename: str,
        mime_type: str,
        *,
        idempotency_key: str,
        operation: Operation,
        metadata: Mapping[str, str] | None = None,
        policy: Mapping[str, Any] | None = None,
        redaction_style: str | None = None,
        output_format: str | None = None,
    ) -> Job:
        """Create a file job; options left out are not sent, so the API defaults apply."""
        payload: dict[str, Any] = {}
        if output_format:
            payload["output_format"] = output_format
        if policy is not None:
            payload["policy"] = dict(policy)
        if redaction_style:
            payload["redaction_style"] = redaction_style
        if metadata:
            payload["metadata"] = dict(metadata)
        boundary = f"modeio-{secrets.token_hex(16)}"
        body = multipart_body(boundary, payload, filename, mime_type, content)
        return self._create(body, f"multipart/form-data; boundary={boundary}", idempotency_key, operation)

    def _post_sync(self, path: str, payload: Mapping[str, Any], operation: Operation) -> HttpResponse:
        headers = {**self._auth_headers(), "Content-Type": "application/json; charset=utf-8"}
        try:
            response = self._request(
                "POST",
                self._url(path),
                headers=headers,
                body=json.dumps(dict(payload), ensure_ascii=False).encode("utf-8"),
                operation=operation,
                request_timeout=SYNC_REQUEST_TIMEOUT_SECONDS,
                retry_codes=SYNC_RETRY_AFTER_CODES,
            )
        except OSError as error:
            detail = localized(
                "没有收到 ModeIO API 的响应；请检查网络和 API 地址。",
                "No response from ModeIO. Check your network connection and API URL.",
            )
            raise ModeIOApiError(make_problem("MODEIO_REQUEST_FAILED", detail, 502, retryable=True)) from error
        if response.status != 200:
            raise response_error(response)
        return response

    def detect_text(
        self, text: str, *, operation: Operation, policy: Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        """Return positions relative to the original text. Never include a redaction style or a source-text echo."""
        payload: dict[str, Any] = {"text": text}
        if policy is not None:
            payload["policy"] = dict(policy)
        response = self._post_sync("v1/detections/text", payload, operation)
        result = parse_json_object(response)
        if not _valid_detection_report(result):
            request_id = str(result.get("request_id") or response.header("X-Request-Id") or "")
            problem = make_problem(
                "INVALID_TEXT_RESPONSE",
                localized("ModeIO API 的位置报告无效。", "The detection report is invalid."),
                502,
                request_id,
            )
            raise ModeIOApiError(problem, response.status)
        return result

    def redact_text(
        self,
        text: str,
        *,
        operation: Operation,
        policy: Mapping[str, Any] | None = None,
        redaction_style: str | None = None,
    ) -> dict[str, Any]:
        """``POST /v1/redactions/text``: the redacted ``text`` with counts, usage and billing, in one answer; no job is created.

        A network failure is not retried: the request may have been processed and charged, and there is no job to fetch.
        """
        payload: dict[str, Any] = {"text": text}
        if policy is not None:
            payload["policy"] = dict(policy)
        if redaction_style:
            payload["redaction_style"] = redaction_style
        response = self._post_sync("v1/redactions/text", payload, operation)
        result = parse_json_object(response)
        if not isinstance(result.get("text"), str):
            request_id = str(result.get("request_id") or response.header("X-Request-Id") or "")
            problem = make_problem(
                "INVALID_TEXT_RESPONSE",
                localized("ModeIO API 的响应缺少脱敏后的 text。", "The response is missing the redacted text."),
                502,
                request_id,
            )
            raise ModeIOApiError(problem, response.status)
        return result

    def assess(
        self,
        assessment_id: str,
        payload: Mapping[str, Any],
        *,
        operation: Operation,
    ) -> AssessmentOutput:
        """Call one of the four synchronous assessment endpoints; network failures are not retried."""
        path = ASSESSMENT_PATHS.get(assessment_id)
        if path is None:
            raise ValueError(f"Unknown assessment_id: {assessment_id}")
        response = self._post_sync(path, payload, operation)
        result = parse_json_object(response)
        request_id = str(result.get("request_id") or response.header("X-Request-Id") or "")
        _validate_assessment_body(assessment_id, result, request_id, response.status)
        return AssessmentOutput(assessment_id=assessment_id, result=result, request_id=request_id)

    def get_job(self, job_id: str, operation: Operation, job: Mapping[str, Any] | None = None) -> Job:
        url = self._url(f"v1/redactions/{quote(job_id, safe='')}")
        try:
            response = self._request("GET", url, headers=self._auth_headers(), body=None, operation=operation, job=job)
        except OSError as error:
            detail = localized(
                "轮询 ModeIO API 失败；请使用已有 job_id 稍后查询。",
                "Could not check job status. Try again later with the same job_id.",
            )
            raise ModeIOApiError(
                make_problem("MODEIO_REQUEST_FAILED", detail, 502, retryable=True), None, job
            ) from error
        if response.status != 200:
            raise response_error(response, job)
        return parse_json_object(response, job)

    def check_credentials(self, operation: Operation) -> None:
        """Raise ``ModeIOApiError`` unless the address is a ModeIO API that accepts the key; nothing is created or charged.

        Any unknown path on the API answers ``404 NOT_FOUND`` without checking a key, so a keyed 404 alone does not
        prove the address. The job route authenticates inside its handler: read without the key, it must answer
        ``401 UNAUTHORIZED``. With a valid key the nonexistent job gets ``404 NOT_FOUND`` or a
        ModeIO ``403 FORBIDDEN`` when that key has no redaction permission.
        """
        url = self._url(f"v1/redactions/{CREDENTIAL_PROBE_JOB_ID}")
        headers = self._auth_headers()
        anonymous = self._probe(url, {}, operation)
        if anonymous.status != 401 or problem_from_response(anonymous).get("code") != "UNAUTHORIZED":
            if anonymous.status == 429 or anonymous.status >= 500:
                raise response_error(anonymous)
            raise self._not_a_modeio_api(anonymous.status)
        keyed = self._probe(url, headers, operation)
        problem = problem_from_response(keyed)
        if keyed.status == 404 and problem.get("code") == "NOT_FOUND":
            return
        if (
            keyed.status == 403
            and problem.get("code") == "FORBIDDEN"
            and problem.get("type") == "https://docs.modeio.com/errors/forbidden"
        ):
            return
        if keyed.status in {401, 403, 429} or keyed.status >= 500:
            raise response_error(keyed)
        raise self._not_a_modeio_api(keyed.status)

    def _probe(self, url: str, headers: Mapping[str, str], operation: Operation) -> HttpResponse:
        try:
            return self._request("GET", url, headers=headers, body=None, operation=operation)
        except OSError as error:
            detail = localized(
                "无法连接 ModeIO API；请检查网络和 API 地址。",
                "Unable to connect to ModeIO. Check your network connection and API URL.",
            )
            raise ModeIOApiError(make_problem("MODEIO_REQUEST_FAILED", detail, 502, retryable=True)) from error

    def _not_a_modeio_api(self, status: int) -> ModeIOApiError:
        """The address does not reach the ModeIO job route: another site, or a base URL with an extra path such as /v1."""
        detail = (
            f"The URL has no ModeIO jobs endpoint (HTTP {status}). Use the base URL without /v1 or other paths."
            if ENGLISH
            else f"该地址下没有 ModeIO 的任务接口（HTTP {status}）；API 地址只填到域名，不要带 /v1 或其他路径。"
        )
        return ModeIOApiError(make_problem("NOT_A_MODEIO_API", detail, 502), status)

    def poll_until_terminal(self, initial_job: Mapping[str, Any], operation: Operation) -> Job | WaitTimeout:
        current = dict(initial_job)
        while True:
            status = current.get("status")
            if status in TERMINAL_STATUSES:
                return current
            if status not in PENDING_STATUSES:
                raise invalid_job(
                    current,
                    (
                        f"Unexpected job status {status!r}."
                        if ENGLISH
                        else f"ModeIO API 返回未知 job 状态：{status!r}。"
                    ),
                )
            job_id = current.get("job_id")
            if not isinstance(job_id, str) or not job_id:
                raise invalid_job(current, localized("ModeIO API 响应缺少 job_id。", "The response is missing job_id."))
            remaining = operation.deadline_at - self._clock()
            if remaining <= 0:
                return WaitTimeout(current, operation.deadline_seconds)
            self._sleep(min(clamp_poll_interval(current.get("retry_after_seconds")), remaining))
            if self._clock() >= operation.deadline_at:
                return WaitTimeout(current, operation.deadline_seconds)
            try:
                current = self.get_job(job_id, operation, current)
            except ModeIOApiError as error:
                if error.status_code == 429 and error.code == RATE_LIMIT_CODE:
                    return WaitTimeout(current, operation.deadline_seconds)
                raise

    def download(self, job: Mapping[str, Any], operation: Operation) -> CompletedOutput:
        output_file = job.get("output_file")
        if job.get("status") != "completed" or not isinstance(output_file, dict):
            raise invalid_job(
                job, localized("completed job 缺少 output_file。", "The completed job is missing output_file.")
            )
        size = output_file.get("size_bytes")
        if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
            raise invalid_job(
                job,
                localized(
                    "completed job 的 output_file.size_bytes 无效。",
                    "The completed job has an invalid output_file.size_bytes.",
                ),
            )
        if size > MAX_OUTPUT_BYTES:
            raise self._output_too_large(job)
        job_id = job.get("job_id")
        if not isinstance(job_id, str) or not job_id:
            raise invalid_job(job, localized("ModeIO API 响应缺少 job_id。", "The response is missing job_id."))
        url = self._url(f"v1/redactions/{quote(job_id, safe='')}/download")
        try:
            response = self._request(
                "GET",
                url,
                headers=self._auth_headers(),
                body=None,
                operation=operation,
                max_body_bytes=MAX_OUTPUT_BYTES,
                job=job,
            )
        except BodyTooLargeError as error:
            raise self._output_too_large(job) from error
        except OSError as error:
            detail = localized(
                "下载 ModeIO 脱敏结果失败；请使用已有 job_id 稍后重试。",
                "Could not download the result. Try again later with the same job_id.",
            )
            raise ModeIOApiError(
                make_problem("MODEIO_REQUEST_FAILED", detail, 502, retryable=True), None, job
            ) from error
        if response.status != 200:
            raise response_error(response, job)
        if not response.body:
            problem = make_problem(
                "EMPTY_OUTPUT_FILE",
                localized("ModeIO API 返回了空的脱敏文件。", "The downloaded file is empty."),
                502,
                str(job.get("request_id") or ""),
                True,
            )
            raise ModeIOApiError(problem, None, job)
        if len(response.body) != size:
            raise invalid_job(
                job,
                localized(
                    "下载的脱敏文件大小与 output_file.size_bytes 不一致。",
                    "The file size does not match output_file.size_bytes.",
                ),
            )
        return CompletedOutput(dict(job), response.body, output_file)

    def complete(self, created: Mapping[str, Any], operation: Operation) -> CompletedOutput | WaitTimeout:
        """Poll ``created`` to a terminal state and download the output of a completed job."""
        job = self.poll_until_terminal(created, operation)
        if isinstance(job, WaitTimeout):
            return job
        if job.get("status") != "completed":
            raise ModeIOApiError(terminal_problem(job), None, job)
        return self.download(job, operation)

    def _create(self, body: bytes, content_type: str, idempotency_key: str, operation: Operation) -> Job:
        """POST the job; a network failure is retried once with the same ``Idempotency-Key``."""
        key = (idempotency_key or "").strip()
        if not key:
            raise ValueError("Create requests must provide Idempotency-Key.")
        headers = {**self._auth_headers(), "Content-Type": content_type, "Idempotency-Key": key}
        for attempt in range(1, CREATE_ATTEMPTS + 1):
            try:
                response = self._request(
                    "POST", self._url("v1/redactions"), headers=headers, body=body, operation=operation
                )
            except OSError as error:
                if attempt < CREATE_ATTEMPTS:
                    self._sleep_within_budget(CREATE_RETRY_DELAY_SECONDS, operation)
                    continue
                detail = localized(
                    "无法连接 ModeIO API；请检查网络和 API 地址。",
                    "Unable to connect to ModeIO. Check your network connection and API URL.",
                )
                raise ModeIOApiError(make_problem("MODEIO_REQUEST_FAILED", detail, 502, retryable=True)) from error
            if response.status != 202:
                raise response_error(response)
            return parse_json_object(response)
        raise AssertionError("create attempts exhausted")

    def _request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        body: bytes | None,
        operation: Operation,
        max_body_bytes: int | None = None,
        job: Mapping[str, Any] | None = None,
        request_timeout: float | None = None,
        retry_codes: Mapping[int, frozenset[str]] = RETRY_AFTER_CODES,
    ) -> HttpResponse:
        """One request within the operation budget; valid ``retry_codes`` responses wait and retry the same request."""
        while True:
            remaining = operation.deadline_at - self._clock()
            if remaining <= 0:
                raise self._operation_timeout(job)
            timeout = max(0.001, min(request_timeout or self._request_timeout_seconds, remaining))
            response = self._transport.request(
                method, url, headers=headers, body=body, timeout=timeout, max_body_bytes=max_body_bytes
            )
            retry_after = rate_limit_retry_after(response, job, retry_codes)
            if retry_after is None:
                return response
            if retry_after >= operation.deadline_at - self._clock():
                raise response_error(response, job)
            self._sleep(retry_after)

    def _sleep_within_budget(self, seconds: float, operation: Operation) -> None:
        if seconds >= operation.deadline_at - self._clock():
            raise self._operation_timeout(None)
        self._sleep(seconds)

    def _url(self, path: str) -> str:
        return urljoin(self._base_url, path)

    def _auth_headers(self) -> dict[str, str]:
        if not self._api_key or not all("!" <= c <= "~" for c in self._api_key):
            raise ModeIOApiError(
                make_problem(
                    "UNAUTHORIZED",
                    localized(
                        "请检查 API Key 是否含有空格或无效字符。", "Check the API key for spaces or invalid characters."
                    ),
                    401,
                ),
                401,
            )
        headers = {"Authorization": f"Bearer {self._api_key}"}
        if ENGLISH:
            headers["Accept-Language"] = "en"
        return headers

    @staticmethod
    def _operation_timeout(job: Mapping[str, Any] | None) -> ModeIOApiError:
        problem = make_problem(
            "MODEIO_OPERATION_TIMEOUT",
            localized("ModeIO API 操作超过总等待预算。", "The operation timed out."),
            408,
            retryable=True,
        )
        return ModeIOApiError(problem, 408, job)

    @staticmethod
    def _output_too_large(job: Mapping[str, Any]) -> ModeIOApiError:
        detail = (
            f"The result exceeds the {MAX_OUTPUT_BYTES // (1024 * 1024)} MB download limit."
            if ENGLISH
            else f"脱敏文件超过 adapter 的 {MAX_OUTPUT_BYTES // (1024 * 1024)}MB 输出上限。"
        )
        return ModeIOApiError(
            make_problem("OUTPUT_TOO_LARGE", detail, 502, str(job.get("request_id") or "")), None, job
        )


RedactClient = ModeIOClient
