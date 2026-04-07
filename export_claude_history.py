"""Library utilities for parsing and exporting Claude JSONL history."""

import datetime
import json
import os
import re


def _normalize_datetime(value):
    if not isinstance(value, datetime.datetime):
        return None
    if value.tzinfo is not None:
        value = value.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return value


def _epoch_to_datetime(value):
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None

    if numeric > 1e12:
        numeric = numeric / 1000.0

    try:
        dt = datetime.datetime.fromtimestamp(numeric, tz=datetime.timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    return _normalize_datetime(dt)


def parse_timestamp(rec: dict) -> datetime.datetime | None:
    raw_value = rec.get("_audit_timestamp")
    if raw_value is None:
        raw_value = rec.get("timestamp")
    if raw_value is None:
        raw_value = rec.get("sentAt")
    if raw_value is None:
        return None

    if isinstance(raw_value, (int, float)):
        return _epoch_to_datetime(raw_value)

    if isinstance(raw_value, str):
        text = raw_value.strip()
        if not text:
            return None
        if re.fullmatch(r"\d+(?:\.\d+)?", text):
            return _epoch_to_datetime(text)
        try:
            dt = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
        return _normalize_datetime(dt)

    return None


def extract_user_text(rec: dict) -> str:
    message = rec.get("message", {})
    if not isinstance(message, dict):
        message = {}
    content = message.get("content", rec.get("content", ""))

    if isinstance(content, str):
        return content.strip()

    if isinstance(content, list):
        text_parts = []
        for item in content:
            if not isinstance(item, dict):
                continue
            if item.get("type") != "text":
                continue
            text_value = item.get("text", "")
            if isinstance(text_value, str) and text_value.strip():
                text_parts.append(text_value.strip())
        return "\n".join(text_parts).strip()

    return ""


def extract_user_tool_results(rec: dict) -> list[dict]:
    message = rec.get("message", {})
    if not isinstance(message, dict):
        return []

    content = message.get("content", [])
    if not isinstance(content, list):
        return []

    results = []
    for item in content:
        if not isinstance(item, dict):
            continue
        if item.get("type") != "tool_result":
            continue
        results.append(
            {
                "tool_use_id": str(item.get("tool_use_id", "") or ""),
                "content": item.get("content", ""),
            }
        )
    return results


def extract_assistant_text(rec: dict) -> str:
    message = rec.get("message", {})
    if not isinstance(message, dict):
        return ""

    content = message.get("content", [])
    if isinstance(content, list):
        for item in content:
            if not isinstance(item, dict):
                continue
            if item.get("type") != "text":
                continue
            text_value = item.get("text", "")
            if isinstance(text_value, str):
                return text_value.strip()
            return str(text_value).strip()
        return ""

    if isinstance(content, str):
        return content.strip()

    return ""


def extract_tool_uses(rec: dict) -> list[dict]:
    message = rec.get("message", {})
    if not isinstance(message, dict):
        return []

    content = message.get("content", [])
    if not isinstance(content, list):
        return []

    tool_uses = []
    for item in content:
        if not isinstance(item, dict):
            continue
        if item.get("type") != "tool_use":
            continue

        tool_input = item.get("input", {})
        if not isinstance(tool_input, dict):
            tool_input = {}

        tool_uses.append(
            {
                "name": str(item.get("name", "") or ""),
                "input": tool_input,
            }
        )
    return tool_uses


def parse_record(rec: dict) -> dict | None:
    record_kind = rec.get("type")
    timestamp = parse_timestamp(rec) or datetime.datetime.min
    uuid = str(rec.get("uuid", "") or "")
    session_id = str(rec.get("session_id", rec.get("sessionId", "")) or "")

    text = ""
    tool_uses = []
    tool_results = []
    record_type = ""

    if record_kind == "user":
        record_type = "user"
        text = extract_user_text(rec)
        tool_results = extract_user_tool_results(rec)
    elif record_kind == "assistant":
        record_type = "assistant"
        text = extract_assistant_text(rec)
        tool_uses = extract_tool_uses(rec)
    elif record_kind == "system":
        record_type = "system"
        subtype = str(rec.get("subtype", "") or "")
        text = f"System {subtype}: session_id={session_id}".strip()
    elif record_kind == "queue-operation":
        if rec.get("operation") != "enqueue":
            return None
        record_type = "system"
        text = str(rec.get("content", "") or "").strip()
    elif record_kind == "rate_limit_event":
        return None
    else:
        return None

    if not text and not tool_uses and not tool_results:
        return None

    return {
        "record_type": record_type,
        "timestamp": timestamp,
        "uuid": uuid,
        "session_id": session_id,
        "text": text,
        "tool_uses": tool_uses,
        "tool_results": tool_results,
    }


def collect_records(
    input_paths: list,
    speakers: set,
    start_dt,
    end_dt,
    include_tools: bool = True,
) -> list[dict]:
    records = []
    seen_uuids = set()

    start_limit = _normalize_datetime(start_dt) if start_dt else None
    end_limit = _normalize_datetime(end_dt) if end_dt else None

    for input_path in input_paths:
        try:
            handle = open(input_path, "r", encoding="utf-8")
        except OSError:
            continue

        with handle:
            for line in handle:
                raw = line.strip()
                if not raw:
                    continue
                try:
                    rec = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if not isinstance(rec, dict):
                    continue

                parsed = parse_record(rec)
                if parsed is None:
                    continue

                if speakers and parsed.get("record_type") not in speakers:
                    continue

                timestamp = parsed.get("timestamp", datetime.datetime.min)
                if start_limit and timestamp < start_limit:
                    continue
                if end_limit and timestamp > end_limit:
                    continue

                if not include_tools:
                    text = str(parsed.get("text", "") or "").strip()
                    if not text and (parsed.get("tool_uses") or parsed.get("tool_results")):
                        continue

                uuid = parsed.get("uuid", "")
                if uuid:
                    if uuid in seen_uuids:
                        continue
                    seen_uuids.add(uuid)

                records.append(parsed)

    records.sort(key=lambda item: item.get("timestamp", datetime.datetime.min))
    return records


def find_history_files(progress_cb=None) -> list[str]:
    base_paths = [
        os.path.expandvars(r"%LOCALAPPDATA%\Packages\Claude_pzs8sxrjxfjjc\LocalCache\Roaming\Claude"),
        os.path.expandvars(r"%APPDATA%\Claude"),
        os.getcwd(),
    ]

    files = []
    found_count = 0

    for base_path in base_paths:
        if not os.path.isdir(base_path):
            continue
        for root, _dirs, names in os.walk(base_path):
            for name in names:
                lower_name = name.lower()
                if lower_name.endswith((".md", ".txt", ".bak")):
                    continue
                if not lower_name.endswith(".jsonl"):
                    continue
                absolute_path = os.path.abspath(os.path.join(root, name))
                files.append(absolute_path)
                found_count += 1
                if progress_cb and found_count % 20 == 0:
                    try:
                        progress_cb(found_count)
                    except Exception:
                        pass

    return sorted(files)


def _format_timestamp_for_export(ts: datetime.datetime) -> str:
    if ts == datetime.datetime.min:
        return "Unknown time"
    return ts.strftime("%Y-%m-%d %H:%M:%S UTC")


def _truncate_tool_result_content(content, max_chars: int = 2000) -> str:
    if isinstance(content, str):
        text = content
    else:
        try:
            text = json.dumps(content, ensure_ascii=False, indent=2)
        except TypeError:
            text = str(content)

    if len(text) <= max_chars:
        return text
    return text[:max_chars] + f"\n... *(truncated — {len(text)} chars total)*"


def format_records_markdown(
    records: list,
    source_files: list,
    session_label: str = "",
) -> str:
    source_names = ", ".join(
        sorted({os.path.basename(path) for path in source_files if path})
    ) or "Unknown"
    exported_on = datetime.datetime.utcnow().strftime("%Y-%m-%d")

    lines = [
        "# Claude Chat Export",
        f"*Exported: {exported_on} | Sources: {source_names}*",
    ]
    if session_label:
        lines.append(f"*Session: {session_label}*")
    lines.extend(["", "---", ""])

    for record in records:
        record_type = record.get("record_type", "")
        timestamp = record.get("timestamp", datetime.datetime.min)
        timestamp_str = _format_timestamp_for_export(timestamp)
        text = str(record.get("text", "") or "").strip()

        if record_type == "user":
            lines.extend([
                '<div align="right">',
                "",
                f"**👤 User** · *{timestamp_str}*",
                "",
            ])
            if text:
                lines.extend([text, ""])
            lines.extend(["</div>", ""])

            for tool_result in record.get("tool_results", []):
                content = _truncate_tool_result_content(tool_result.get("content", ""))
                lines.extend([
                    "<details>",
                    f"<summary>📋 Tool Result · {timestamp_str}</summary>",
                    "",
                    content,
                    "",
                    "</details>",
                    "",
                ])

            lines.extend(["---", ""])
            continue

        if record_type == "assistant":
            lines.extend([f"**🤖 Assistant** · *{timestamp_str}*", ""])
            if text:
                lines.extend([text, ""])

            for tool_use in record.get("tool_uses", []):
                tool_name = str(tool_use.get("name", "") or "")
                tool_input = tool_use.get("input", {})
                if not isinstance(tool_input, dict):
                    tool_input = {}

                lines.extend([
                    "<details>",
                    f"<summary>🔧 Tool Use · <em>{tool_name}</em> · {timestamp_str}</summary>",
                    "",
                    "```json",
                    json.dumps(tool_input, indent=2, ensure_ascii=False),
                    "```",
                    "",
                    "</details>",
                    "",
                ])

            lines.extend(["---", ""])
            continue

        lines.extend([
            "<details>",
            f"<summary>⚙️ System · {timestamp_str}</summary>",
            "",
            text,
            "",
            "</details>",
            "",
            "---",
            "",
        ])

    return "\n".join(lines).rstrip() + "\n"


def format_records_txt(records: list, source_files: list) -> str:
    source_names = ", ".join(
        sorted({os.path.basename(path) for path in source_files if path})
    ) or "Unknown"
    lines = [
        "Claude Chat Export",
        f"Sources: {source_names}",
        "",
    ]

    for record in records:
        timestamp = record.get("timestamp", datetime.datetime.min)
        timestamp_str = _format_timestamp_for_export(timestamp)
        speaker = record.get("record_type", "")
        text = str(record.get("text", "") or "").strip()

        lines.append(f"[{timestamp_str}] {speaker}")
        if text:
            lines.append(text)

        for tool_use in record.get("tool_uses", []):
            lines.append(
                "TOOL USE: "
                + str(tool_use.get("name", "") or "")
                + "\n"
                + json.dumps(tool_use.get("input", {}), ensure_ascii=False, indent=2)
            )

        for tool_result in record.get("tool_results", []):
            lines.append(
                "TOOL RESULT: "
                + _truncate_tool_result_content(tool_result.get("content", ""))
            )

        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def format_records_jsonl(records: list) -> str:
    lines = []
    for record in records:
        timestamp = record.get("timestamp", datetime.datetime.min)
        if isinstance(timestamp, datetime.datetime) and timestamp != datetime.datetime.min:
            dt_value = timestamp.replace(tzinfo=datetime.timezone.utc).isoformat().replace(
                "+00:00", "Z"
            )
        else:
            dt_value = ""

        payload = {
            "datetime": dt_value,
            "speaker": record.get("record_type", ""),
            "text": record.get("text", ""),
        }
        lines.append(json.dumps(payload, ensure_ascii=False))
    return "\n".join(lines) + ("\n" if lines else "")
