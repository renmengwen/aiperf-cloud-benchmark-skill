#!/usr/bin/env python3
"""Generate a Chinese Markdown report from an AIPerf artifact directory."""

from __future__ import annotations

import argparse
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit


METRICS: tuple[tuple[str, str], ...] = (
    ("request_latency", "请求延迟"),
    ("time_to_first_token", "首 Token 延迟（TTFT）"),
    ("inter_token_latency", "Token 间延迟（ITL）"),
    ("output_token_throughput_per_user", "单用户输出吞吐"),
    ("output_token_throughput", "总输出 Token 吞吐"),
    ("request_throughput", "请求吞吐"),
    ("input_sequence_length", "输入序列长度"),
    ("output_sequence_length", "输出序列长度"),
    ("request_error_rate", "请求错误率"),
)


def load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def display_number(value: Any) -> str:
    number = finite_number(value)
    if number is None:
        return "—"
    magnitude = abs(number)
    if magnitude >= 1000:
        return f"{number:,.1f}"
    if magnitude >= 100:
        return f"{number:.1f}"
    return f"{number:.2f}"


def metric_value(result: dict[str, Any], name: str, field: str = "avg") -> Any:
    metric = result.get(name)
    return metric.get(field) if isinstance(metric, dict) else None


def metric_unit(result: dict[str, Any], name: str) -> str:
    metric = result.get(name)
    unit = metric.get("unit") if isinstance(metric, dict) else None
    return str(unit) if unit else ""


def sanitize_url(raw: Any) -> str:
    if not isinstance(raw, str) or not raw:
        return "—"
    try:
        split = urlsplit(raw)
        host = split.hostname or ""
        if split.port:
            host = f"{host}:{split.port}"
        return urlunsplit((split.scheme, host, split.path, "", ""))
    except ValueError:
        return "<invalid-url>"


def escape_cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def relative_link(report_path: Path, target: Path) -> str:
    try:
        return target.relative_to(report_path.parent).as_posix()
    except ValueError:
        return target.as_posix()


def error_lines(result: dict[str, Any], runner_log: str) -> list[str]:
    errors: list[str] = []
    summary = result.get("error_summary")
    if isinstance(summary, list):
        for item in summary[:10]:
            text = json.dumps(item, ensure_ascii=False) if isinstance(item, dict) else str(item)
            if text and text not in errors:
                errors.append(text)
    if errors:
        return errors
    patterns = (
        r"(?i)(?:HTTP(?: status)?|status(?: code)?|response)\s*[:=]?\s*(?:401|403|404|429|5\d\d)[^\r\n]*",
        r"(?i)\b(?:Unauthorized|Forbidden|Too Many Requests|Internal Server Error|Bad Gateway|Service Unavailable|Gateway Timeout)\b[^\r\n]*",
        r"(?im)^(?:\d{2}:\d{2}:\d{2}(?:\.\d+)?\s+)?(?:ERROR|RUNNER_(?:ERROR|TIMEOUT|FATAL|VALIDATION_ERROR)|Exception|Traceback)\b[^\r\n]*",
    )
    for pattern in patterns:
        for match in re.findall(pattern, runner_log):
            cleaned = match.strip()
            if cleaned and cleaned not in errors:
                errors.append(cleaned)
            if len(errors) >= 10:
                return errors
    return errors


def build_report(
    artifact_dir: Path,
    result: dict[str, Any],
    metadata: dict[str, Any],
    runner_log: str,
    report_path: Path,
) -> str:
    config = result.get("input_config") if isinstance(result.get("input_config"), dict) else {}
    raw_models = config.get("models") if isinstance(config, dict) else None
    models = raw_models if isinstance(raw_models, dict) else {}
    items = models.get("items") if isinstance(models.get("items"), list) else []
    result_model = items[0].get("name") if items and isinstance(items[0], dict) else None
    model = metadata.get("model") or result_model or "未知模型"
    raw_endpoint = config.get("endpoint") if isinstance(config, dict) else None
    endpoint = raw_endpoint if isinstance(raw_endpoint, dict) else {}
    urls = endpoint.get("urls") if isinstance(endpoint.get("urls"), list) else []
    base_url = metadata.get("base_url") or (urls[0] if urls else None)
    conditions = metadata.get("conditions") if isinstance(metadata.get("conditions"), dict) else {}

    exit_code = metadata.get("exit_code")
    error_rate = finite_number(metric_value(result, "request_error_rate"))
    request_count = finite_number(metric_value(result, "request_count"))
    cancelled = bool(result.get("was_cancelled"))
    validation = metadata.get("artifact_validation")
    validation_ok = not isinstance(validation, dict) or bool(validation.get("valid"))
    has_result = bool(result)
    passed = (
        has_result
        and exit_code in (None, 0)
        and not cancelled
        and (error_rate or 0.0) == 0.0
        and validation_ok
    )
    status = "通过" if passed else "未通过"
    errors = error_lines(result, runner_log)
    if metadata.get("timed_out"):
        errors.insert(0, "Runner 达到总超时并终止了本次 AIPerf 进程树。")
    elif exit_code not in (None, 0) and not errors:
        errors.append(f"AIPerf 或 Runner 以非零状态码 {exit_code} 退出。")
    generated = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")

    lines = [
        f"# AIPerf 云模型测试报告：{model}",
        "",
        "## 执行摘要",
        "",
        f"- 测试结论：**{status}**",
        f"- 实际请求数：{display_number(request_count)}",
        f"- 请求错误率：{display_number(error_rate)}%",
        f"- 测试持续时间：{display_number(metric_value(result, 'benchmark_duration'))} 秒",
        f"- 报告生成时间：{generated}",
        "",
    ]
    if passed and request_count is not None and request_count < 20:
        lines.extend(
            [
                "> 本次样本量少于 20，仅适合作为连通性或冒烟验证，不代表稳定的容量与尾延迟结论。",
                "",
            ]
        )
    if not passed:
        lines.extend(
            [
                "> 本次运行未形成完整的成功基准。请先解决下方错误，再扩大请求数或并发。",
                "",
            ]
        )

    lines.extend(
        [
            "## 测试对象与条件",
            "",
            "| 项目 | 值 |",
            "|---|---|",
            f"| 模型 | `{escape_cell(model)}` |",
            f"| Base URL | `{escape_cell(sanitize_url(base_url))}` |",
            f"| Endpoint 类型 | `{escape_cell(conditions.get('endpoint_type') or endpoint.get('type') or 'chat')}` |",
            f"| Endpoint 路径 | `{escape_cell(conditions.get('endpoint_path') or endpoint.get('path') or '默认')}` |",
            f"| Streaming | `{escape_cell(conditions.get('streaming', endpoint.get('streaming', True)))}` |",
            f"| 请求数 | `{escape_cell(conditions.get('requests', '—'))}` |",
            f"| 并发数 | `{escape_cell(conditions.get('concurrency', '—'))}` |",
            f"| 目标 ISL | `{escape_cell(conditions.get('isl', '—'))}` |",
            f"| 目标 OSL | `{escape_cell(conditions.get('osl', '—'))}` |",
            f"| Tokenizer | `{escape_cell(conditions.get('tokenizer', '—'))}` |",
            f"| 单请求超时 | `{escape_cell(conditions.get('request_timeout', '—'))}` 秒 |",
            f"| 进程总超时 | `{escape_cell(conditions.get('process_timeout', '—'))}` 秒 |",
            f"| Record Processors | `{escape_cell(conditions.get('record_processors', '—'))}` |",
            f"| AIPerf 版本 | `{escape_cell(result.get('aiperf_version', metadata.get('aiperf_version', '—')))}` |",
            "",
            "## 核心性能指标",
            "",
            "| 指标 | 平均值 | P50 | P90 | P99 | 单位 |",
            "|---|---:|---:|---:|---:|---|",
        ]
    )
    for key, label in METRICS:
        if key not in result:
            continue
        values = (
            label,
            display_number(metric_value(result, key, "avg")),
            display_number(metric_value(result, key, "p50")),
            display_number(metric_value(result, key, "p90")),
            display_number(metric_value(result, key, "p99")),
            metric_unit(result, key),
        )
        lines.append("| " + " | ".join(values) + " |")

    lines.extend(
        [
            "",
            "## Token 使用量",
            "",
            "| 项目 | Token 数 |",
            "|---|---:|",
            f"| 输入 Token 总量 | {display_number(metric_value(result, 'total_usage_prompt_tokens'))} |",
            f"| 输出 Token 总量 | {display_number(metric_value(result, 'total_usage_completion_tokens'))} |",
            f"| 总 Token 使用量 | {display_number(metric_value(result, 'total_usage_total_tokens'))} |",
            "",
            "## 错误与异常",
            "",
        ]
    )
    if errors:
        lines.extend(f"- `{escape_cell(item)}`" for item in errors)
    else:
        lines.append("未发现请求错误。")

    lines.extend(
        [
            "",
            "## 结果解读",
            "",
            "- 本报告衡量的是从当前测试机到云端 API 的端到端表现，包含公网网络、服务商排队和模型执行时间。",
            "- TTFT 主要反映请求建立、排队和预填充阶段；ITL 与单用户输出吞吐主要反映流式解码体验。",
            "- 使用 `builtin` tokenizer 时，本地 token 计数可能与服务商计费口径不同；如启用服务端 usage，应以服务端统计为准。",
            "- 扩大并发前应先确认错误率为 0，并观察是否出现 HTTP 429、延迟突增或单用户吞吐下降。",
            "",
            "## 产物与可复现性",
            "",
        ]
    )
    for filename, label in (
        ("profile_export_aiperf.json", "汇总 JSON"),
        ("profile_export_aiperf.csv", "汇总 CSV"),
        ("profile_export.jsonl", "逐请求 JSONL"),
        ("runner.log", "脱敏运行日志"),
        ("run-metadata.json", "非敏感运行元数据"),
    ):
        target = artifact_dir / filename
        if target.exists():
            lines.append(f"- [{label}]({relative_link(report_path, target)})")

    if metadata.get("rotation_required"):
        lines.extend(
            [
                "",
                "## 密钥安全处置",
                "",
                "**本次 API Key 曾以明文方式提交到聊天。测试结束后请立即在云服务控制台旋转或吊销该密钥，并更新使用方。**",
            ]
        )
    lines.append("")
    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument("--metadata", type=Path)
    parser.add_argument("--output", type=Path)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    artifact_dir = args.artifact_dir.resolve()
    metadata_path = args.metadata or artifact_dir / "run-metadata.json"
    report_path = (args.output or artifact_dir / "aiperf-cloud-report.md").resolve()
    result = load_json(artifact_dir / "profile_export_aiperf.json")
    metadata = load_json(metadata_path)
    log_path = artifact_dir / "runner.log"
    runner_log = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        build_report(artifact_dir, result, metadata, runner_log, report_path),
        encoding="utf-8",
    )
    print(f"REPORT_PATH={report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
