"""API transport for running version-bound external blind reviews (xAI Grok / OpenAI)."""

import json
import os
from pathlib import Path
import urllib.request

from analysis_db import fingerprint
from core import external_review
from forecast_store import write_new
from gaokao import digest, read_json, require
from mathgen.ai_provider import MAX_BYTES, ProviderError, extract_response_text

PROVIDERS = {
    "xai": {
        "model_family": "xai",
        "api_key_env": "XAI_API_KEY",
        "base_url_env": "XAI_BASE_URL",
        "default_base_url": "https://api.x.ai/v1",
        "default_model": "grok-4.7",
    },
    "openai": {
        "model_family": "openai",
        "api_key_env": "OPENAI_API_KEY",
        "base_url_env": "OPENAI_BASE_URL",
        "default_base_url": "https://api.openai.com/v1",
        "default_model": None,
    },
}

REQUIRED_PACKET_FILES = (
    "student.pdf",
    "student.md",
    "instructions.md",
    "policy-check.json",
    "position-summaries.json",
    "anti-patterns.json",
    "findings-template.json",
)
OPTIONAL_PACKET_FILES = ("listening.md",)
FORBIDDEN_SOLUTION_NAMES = frozenset(
    {
        "solutions.pdf",
        "solutions.md",
        "answer-packet.json",
        "answers.json",
        "draft-solutions.json",
        "paper-solutions.pdf",
    }
)
DEFAULT_MAX_INPUT_CHARS = 240000
DEFAULT_MAX_OUTPUT_TOKENS = 12000
DEFAULT_TIMEOUT = 120

SYSTEM_PROMPT = (
    "You are an independent cross-model blind reviewer for Chinese Gaokao mock exams. "
    "Review ONLY the provided student-facing materials, target-year policy, position summaries, "
    "and anti-pattern catalog. Return a single JSON object that preserves the exact keys and "
    "version hashes of findings-template.json. Never invent unverified flaws; submit an empty "
    "findings list when no substantive defect exists."
)


def resolve_endpoint(provider, base_url=None):
    require(provider in PROVIDERS, "不支持的外审 API 提供方")
    spec = PROVIDERS[provider]
    raw = (base_url or os.environ.get(spec["base_url_env"]) or spec["default_base_url"]).strip().rstrip("/")
    require(raw.startswith("https://"), "外审 API 地址必须使用 https://")
    return raw if raw.endswith("/responses") else raw + "/responses"


def resolve_model(provider, model=None):
    require(provider in PROVIDERS, "不支持的外审 API 提供方")
    chosen = (model or PROVIDERS[provider]["default_model"] or "").strip()
    require(bool(chosen) and len(chosen) < 120, "需要显式指定外审模型名称（--model）")
    return chosen


def load_blind_packet(packet_dir):
    """Load and verify a whitelisted student-only blind-review packet."""
    packet_dir = Path(packet_dir)
    require(packet_dir.is_dir(), "外部盲审导出目录不存在")
    present_names = {entry.name for entry in packet_dir.iterdir()}
    leaked = sorted(present_names & FORBIDDEN_SOLUTION_NAMES)
    require(not leaked, "盲审目录包含禁止出现的答案文件：" + ", ".join(leaked))
    missing = [name for name in REQUIRED_PACKET_FILES if not (packet_dir / name).is_file()]
    require(not missing, "盲审目录缺少必要文件：" + ", ".join(missing))

    template = read_json(packet_dir / "findings-template.json")
    require(template.get("protocol") == external_review.PROTOCOL, "盲审模板协议版本不符")
    pdf_sha = digest(packet_dir / "student.pdf")
    require(template.get("pdf_sha256") == pdf_sha, "盲审目录中的 student.pdf 与模板校验值不一致")

    included = list(REQUIRED_PACKET_FILES)
    payload = {
        "instructions": (packet_dir / "instructions.md").read_text(encoding="utf-8"),
        "student_markdown": (packet_dir / "student.md").read_text(encoding="utf-8"),
        "policy_check": read_json(packet_dir / "policy-check.json"),
        "position_summaries": read_json(packet_dir / "position-summaries.json"),
        "anti_patterns": read_json(packet_dir / "anti-patterns.json"),
        "findings_template": template,
    }
    for name in OPTIONAL_PACKET_FILES:
        path = packet_dir / name
        if path.is_file():
            included.append(name)
            payload[name.removesuffix(".md")] = path.read_text(encoding="utf-8")

    return {
        "packet_dir": packet_dir,
        "included_files": included,
        "template": template,
        "anti_patterns": payload["anti_patterns"],
        "payload": payload,
    }


def build_request(
    packet_dir,
    *,
    provider="xai",
    model=None,
    base_url=None,
    max_output_tokens=DEFAULT_MAX_OUTPUT_TOKENS,
    max_input_chars=DEFAULT_MAX_INPUT_CHARS,
):
    packet = load_blind_packet(packet_dir)
    endpoint = resolve_endpoint(provider, base_url=base_url)
    chosen_model = resolve_model(provider, model=model)
    spec = PROVIDERS[provider]

    user_content = json.dumps(packet["payload"], ensure_ascii=False)
    require(len(user_content) <= max_input_chars, "盲审请求超过上下文字符预算")
    body = {
        "model": chosen_model,
        "store": False,
        "max_output_tokens": min(max_output_tokens, 24000),
        "input": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
        "text": {"format": {"type": "json_object"}},
    }
    meta = {
        "provider": provider,
        "model_family": spec["model_family"],
        "model": chosen_model,
        "endpoint": endpoint,
        "paper_version": packet["template"]["paper_version"],
        "pdf_sha256": packet["template"]["pdf_sha256"],
        "included_files": packet["included_files"],
        "prompt_chars": len(user_content),
        "template_keys": sorted(packet["template"].keys()),
        "api_key_env": spec["api_key_env"],
        "api_key_configured": bool(os.environ.get(spec["api_key_env"])),
    }
    return endpoint, body, packet, meta


def _validate_packet_reply(reply, template, anti_patterns, *, model_family, model):
    require(isinstance(reply, dict), "外审 API 未返回 JSON 对象")
    normalized = dict(reply)
    if not str(normalized.get("model_family", "")).strip():
        normalized["model_family"] = model_family
    if not str(normalized.get("model", "")).strip():
        normalized["model"] = model
    require(normalized.keys() == template.keys(), "外审 API 返回字段与 findings-template.json 不符")
    require(
        normalized["protocol"] == template["protocol"]
        and normalized["paper_version"] == template["paper_version"]
        and normalized["pdf_sha256"] == template["pdf_sha256"],
        "外审 API 回执绑定的试卷版本或 PDF 校验值不符",
    )
    require(isinstance(normalized["findings"], list), "外审 API findings 必须为数组")
    known_rules = {entry["id"] for entry in anti_patterns.get("entries", [])} | set(
        anti_patterns.get("additional_rules", [])
    ) | external_review.EXTRA_RULES
    for item in normalized["findings"]:
        require(
            isinstance(item, dict)
            and {"number", "rule", "severity", "evidence", "revision"} <= item.keys()
            and item.keys() <= {"number", "rule", "severity", "evidence", "revision", "repair_numbers"},
            "外审 API 缺陷项缺少必要字段",
        )
        require(type(item["number"]) is int and item["number"] >= 0, "外审 API 缺陷题号无效")
        require(item["rule"] in known_rules and item["severity"] in ("fatal", "major"), "外审 API 规则或严重度无效")
        require(
            all(isinstance(item[k], str) and item[k].strip() for k in ("evidence", "revision")),
            "外审 API 缺陷缺少证据或改法",
        )
    return normalized


def run_review(
    root,
    packet_dir,
    output_path,
    *,
    provider="xai",
    model=None,
    base_url=None,
    dry_run=False,
    import_to=None,
    timeout=DEFAULT_TIMEOUT,
    max_output_tokens=DEFAULT_MAX_OUTPUT_TOKENS,
    transport=None,
):
    output_path = Path(output_path)
    endpoint, body, packet, meta = build_request(
        packet_dir,
        provider=provider,
        model=model,
        base_url=base_url,
        max_output_tokens=max_output_tokens,
    )
    if dry_run:
        return {
            "state": "dry_run",
            **meta,
            "output": str(output_path),
            "import_to": str(import_to) if import_to else None,
        }

    key = os.environ.get(meta["api_key_env"])
    if not key:
        raise ProviderError(
            f"未配置 {meta['api_key_env']}，无法调用 {provider} 外审 API（可先加 --dry-run 离线检查导出包）"
        )
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
        },
    )
    sender = transport or urllib.request.urlopen
    try:
        with sender(request, timeout=min(timeout, 300)) as response:
            data = response.read(MAX_BYTES + 1)
    except Exception:
        raise ProviderError("外部盲审 API 请求失败或超时。详细请求头与密钥未写入日志") from None
    require(len(data) <= MAX_BYTES, "外部盲审 API 响应超过大小限制")
    try:
        envelope = json.loads(data)
    except ValueError:
        raise ProviderError("外部盲审 API 响应不是合法 JSON") from None
    if envelope.get("status") != "completed":
        raise ProviderError("外部盲审 API 输出未完成")
    text = extract_response_text(envelope)
    try:
        raw_reply = json.loads(text)
    except ValueError:
        raise ProviderError("外部盲审模型正文不是合法 JSON") from None

    reply = _validate_packet_reply(
        raw_reply,
        packet["template"],
        packet["anti_patterns"],
        model_family=meta["model_family"],
        model=meta["model"],
    )
    write_new(output_path, reply)
    result = {
        "state": "external_review_completed",
        "provider": provider,
        "model_family": reply["model_family"],
        "model": reply["model"],
        "endpoint": endpoint,
        "paper_version": reply["paper_version"],
        "pdf_sha256": reply["pdf_sha256"],
        "findings_count": len(reply["findings"]),
        "output": str(output_path),
        "reply_sha256": fingerprint(reply),
        "response_id": envelope.get("id"),
        "usage": envelope.get("usage"),
    }
    if import_to:
        result["import"] = external_review.import_reply(root, Path(import_to), reply)
    return result
