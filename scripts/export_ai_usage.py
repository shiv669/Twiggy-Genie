"""Export sanitized visible messages from completed Twiggy Genie Codex turns."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
IST = ZoneInfo("Asia/Kolkata")
REDACTIONS = (
    ("provider_key", re.compile(r"(?i)\b(?:nvapi-[A-Za-z0-9_-]{12,}|sk-[A-Za-z0-9_-]{20,})\b")),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("bearer_token", re.compile(r"(?i)(\bBearer\s+)[A-Za-z0-9._~+/=-]{16,}")),
    ("database_url", re.compile(r"(?i)\b(?:postgres(?:ql)?|mysql|redis)://[^\s\"'<>]+")),
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----[\s\S]*?-----END (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("sensitive_assignment", re.compile(
        r"(?i)(\b(?:NVIDIA_API|GROQ_API|GEMINI_API|OPENROUTER_API|CLOUDFLARE_API_TOKEN|CLOUDFLARE_ACCOUNT_ID|AI_GATEWAY_API_KEY|OPENAI_API_KEY|AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|AWS_SESSION_TOKEN|PGPASSWORD|DB_PASSWORD|DATABASE_PASSWORD|CLIENT_SECRET)\s*=\s*[\"']?)(?!\[REDACTED\])([^\s\"'<>]{8,})")),
    ("password_assignment", re.compile(
        r"(?i)(\b(?:password|passwd)\s*[:=]\s*[\"']?)(?!\[REDACTED\])([^\s\"'<>]{8,})")),
    ("confirmation_secret", re.compile(
        r"(?i)(\b(?:high_value_confirmation_id|confirmation_id|confirmation_token)\b\s*[:=]\s*[\"']?)(?!\[REDACTED\])([A-Za-z0-9._~-]{12,})")),
    ("auth_token_field", re.compile(
        r"(?i)([\"'](?:access_token|refresh_token|bearer_token)[\"']\s*:\s*[\"'])(?!\[REDACTED\])([^\"']{16,})")),
    ("aws_account_id", re.compile(r"(?i)(\b(?:AWS\s+)?account(?:\s+ID)?\s*(?:is\s*)?[:#]?\s*)\d{12}\b")),
    ("email_address", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")),
    ("phone_number", re.compile(r"(?i)(\b(?:phone|mobile)(?:\s+number)?\s*[:=]\s*)(?:\+?\d[\d -]{8,}\d)")),
    ("windows_account_path", re.compile(r"(?i)(\b[A-Z]:\\Users\\)[^\\\s<>]+")),
)

GIT_SECRET_PATTERN = (
    r"nvapi-[A-Za-z0-9_-]{12,}|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|"
    r"(?i:Bearer\s+[A-Za-z0-9._~+/=-]{16,})|"
    r"(?i:\b(?:postgres(?:ql)?|mysql|redis)://[^:/[:space:]]+:[^@[:space:]]+@)|"
    r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----|"
    r"(?i:\b(?:NVIDIA_API|GROQ_API|GEMINI_API|OPENROUTER_API|CLOUDFLARE_API_TOKEN|CLOUDFLARE_ACCOUNT_ID|AI_GATEWAY_API_KEY|OPENAI_API_KEY|AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|AWS_SESSION_TOKEN|PGPASSWORD|DB_PASSWORD|DATABASE_PASSWORD|CLIENT_SECRET)\s*=\s*[A-Za-z0-9/+._-]{8,})|"
    r"(?i:\b(?:password|passwd)\s*[:=]\s*[A-Za-z0-9/+._-]{8,})|"
    r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b|"
    r"(?i:\bAWS\s+account(?:\s+ID)?\s*[:#]?\s*\d{12}\b)"
)


def as_text(event):
    payload = event.get("payload") or {}
    role = payload.get("role")
    if role == "user":
        allowed = {"input_text"}
    elif role == "assistant":
        allowed = {"output_text"}
    else:
        return None
    chunks = [part.get("text", "") for part in payload.get("content", [])
              if isinstance(part, dict) and part.get("type") in allowed and isinstance(part.get("text"), str)]
    text = "\n".join(chunks)
    if not text.strip() or (role == "user" and text.lstrip().startswith("<environment_context>")):
        return None
    return role, payload, text


def sanitize(text):
    counts = Counter()
    for label, pattern in REDACTIONS:
        if label in ("bearer_token", "sensitive_assignment", "confirmation_secret", "auth_token_field"):
            def replace(match, category=label):
                counts[category] += 1
                if category == "bearer_token":
                    return match.group(1) + "[REDACTED]"
                if category in ("sensitive_assignment", "confirmation_secret"):
                    return match.group(1) + "[REDACTED]"
                return match.group(1) + "[REDACTED]"
            text = pattern.sub(replace, text)
        else:
            text, found = pattern.subn(
                lambda match, category=label: (counts.update([category]) or "[REDACTED]"), text)
            if found:
                counts[label] += found - counts[label]
    return text, counts


def parse_rollout(path):
    parsed = []
    errors = 0
    with path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            try:
                parsed.append((line_number, json.loads(line)))
            except (json.JSONDecodeError, UnicodeDecodeError):
                errors += 1
    metadata = next((row.get("payload", {}) for _, row in parsed if row.get("type") == "session_meta"), None)
    return parsed, metadata, errors


def same_path(left, right):
    return os.path.normcase(os.path.normpath(str(left))) == os.path.normcase(os.path.normpath(str(right)))


def discover(home, project):
    folders = [home / "sessions", home / "archived_sessions", home / "archive"]
    found = []
    unreadable = 0
    missing = []
    for folder in folders:
        if not folder.exists():
            continue
        for path in folder.rglob("*.jsonl"):
            try:
                parsed, meta, errors = parse_rollout(path)
            except OSError:
                unreadable += 1
                continue
            if not meta:
                continue
            cwd = meta.get("cwd") or meta.get("working_directory")
            if cwd and same_path(cwd, project):
                found.append((path, meta, parsed, errors))
                unreadable += errors
    present = {meta.get("id") or meta.get("session_id") for _, meta, _, _ in found}
    for database in home.glob("state*.sqlite"):
        try:
            with sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True) as connection:
                columns = {row[1] for row in connection.execute("PRAGMA table_info(threads)")}
                required = {"id", "cwd", "rollout_path"}
                if not required.issubset(columns):
                    continue
                query = "SELECT id, cwd, rollout_path FROM threads"
                for session_id, cwd, rollout_path in connection.execute(query):
                    if cwd and same_path(cwd, project) and session_id not in present:
                        target = Path(rollout_path)
                        if not target.is_absolute():
                            target = home / target
                        if not target.exists():
                            missing.append({"session_id": session_id, "record": str(target)})
        except (OSError, sqlite3.Error):
            unreadable += 1
    return found, unreadable, missing


def extract_session(meta, rows):
    completed_turns = set()
    latest_complete_at = None
    completed_item_turn = {}
    for _, row in rows:
        payload = row.get("payload") or {}
        if row.get("type") != "event_msg":
            continue
        if payload.get("type") == "task_complete":
            if payload.get("turn_id"):
                completed_turns.add(payload["turn_id"])
            stamp = row.get("timestamp")
            if stamp:
                latest_complete_at = max(latest_complete_at or stamp, stamp)
        elif payload.get("type") == "item_completed":
            item_id = (payload.get("item") or {}).get("id")
            if item_id:
                completed_item_turn[item_id] = payload.get("turn_id")

    messages, redactions = [], Counter()
    verified_ids = set()
    for ordinal, row in rows:
        if row.get("type") != "response_item":
            continue
        visible = as_text(row)
        if visible is None:
            continue
        role, payload, text = visible
        stamp = row.get("timestamp")
        if not stamp:
            continue
        turn_id = completed_item_turn.get(payload.get("id"))
        if role == "assistant":
            if turn_id not in completed_turns:
                continue
        elif latest_complete_at is None or stamp > latest_complete_at:
            continue
        clean, removed = sanitize(text)
        redactions.update(removed)
        try:
            utc = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        except ValueError:
            continue
        messages.append({"id": payload.get("id"), "role": role, "phase": payload.get("phase"),
                         "timestamp_utc": utc.astimezone(dt.timezone.utc),
                         "timestamp_ist": utc.astimezone(IST), "turn_id": turn_id,
                         "ordinal": ordinal, "text": clean})
        if payload.get("id"):
            verified_ids.add(payload["id"])
    unique = {}
    for message in messages:
        key = (meta.get("id") or meta.get("session_id"), message["id"])
        unique[key] = message
    ordered = sorted(unique.values(), key=lambda msg: (msg["timestamp_utc"], msg["ordinal"]))
    return ordered, redactions, len(verified_ids), len(unique)


def render(sessions, totals):
    lines = [
        "Twiggy Genie | Codex development conversation archive",
        "Source: visible response_item records in local Codex rollout JSONL.",
        "Included: user input_text and assistant output_text from completed turns only.",
        "Excluded: system/developer messages, model reasoning, tool payloads, non-project sessions, and the active incomplete turn.",
        "Sensitive values are replaced with [REDACTED]. Re-running the exporter rebuilds this file from source IDs; it never appends.",
        f"Sessions: {totals['sessions']} | User messages: {totals['user_messages']} | Assistant messages: {totals['assistant_messages']}",
        "",
    ]
    for session_id, messages in sessions:
        lines.extend([f"=== SESSION {session_id} ===", ""])
        for message in messages:
            role = "USER" if message["role"] == "user" else ("ASSISTANT / FINAL" if message["phase"] == "final_answer" else "ASSISTANT / COMMENTARY")
            utc = message["timestamp_utc"].isoformat(timespec="milliseconds").replace("+00:00", "Z")
            local = message["timestamp_ist"].isoformat(timespec="milliseconds")
            lines.extend([f"[{local} IST | source {utc}] {role} | message {message['id']}", message["text"], ""])
    return "\n".join(lines).rstrip() + "\n"


def scan_git_history(root):
    revisions = subprocess.run(["git", "rev-list", "--all"], cwd=root, check=True,
                               capture_output=True, text=True).stdout.splitlines()
    findings = []
    for revision in revisions:
        result = subprocess.run(["git", "grep", "-I", "-n", "-E", GIT_SECRET_PATTERN, revision, "--"],
                                cwd=root, capture_output=True, text=True)
        for line in result.stdout.splitlines():
            fields = line.split(":", 3)
            if len(fields) >= 3:
                findings.append({"commit": fields[0][:12], "path": fields[1], "line": fields[2]})
    return findings


def atomic_write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-home", type=Path, default=Path(os.getenv("CODEX_HOME", Path.home() / ".codex")))
    parser.add_argument("--project-root", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, default=ROOT / "logs.txt")
    parser.add_argument("--scan-git-history", action="store_true")
    args = parser.parse_args()
    project = args.project_root.resolve()
    home = args.codex_home.expanduser().resolve()
    candidates, unreadable, missing = discover(home, project)
    sessions, redactions = [], Counter()
    all_source_ids, all_export_ids = 0, set()
    for path, meta, rows, _ in candidates:
        session_id = meta.get("id") or meta.get("session_id") or path.stem
        messages, removed, source_count, unique_count = extract_session(meta, rows)
        if not any("twiggy" in message["text"].casefold() or "twiggy_genie_v1" in message["text"].casefold()
                   for message in messages):
            continue
        redactions.update(removed)
        all_source_ids += source_count
        all_export_ids.update((session_id, message["id"]) for message in messages if message["id"])
        sessions.append((session_id, messages))
    sessions.sort(key=lambda item: item[1][0]["timestamp_utc"] if item[1] else dt.datetime.max.replace(tzinfo=dt.timezone.utc))
    users = sum(message["role"] == "user" for _, messages in sessions for message in messages)
    assistants = sum(message["role"] == "assistant" for _, messages in sessions for message in messages)
    totals = {"sessions": len(sessions), "user_messages": users, "assistant_messages": assistants}
    atomic_write(args.output.resolve(), render(sessions, totals))
    git_findings = scan_git_history(project) if args.scan_git_history else []
    all_messages = [message for _, rows in sessions for message in rows]
    result = {**totals, "source_visible_records": all_source_ids, "unique_exported_message_ids": len(all_export_ids),
              "earliest_ist": all_messages[0]["timestamp_ist"].isoformat() if all_messages else None,
              "latest_ist": all_messages[-1]["timestamp_ist"].isoformat() if all_messages else None,
              "redactions": dict(sorted(redactions.items())), "unreadable_records": unreadable,
              "missing_session_files": missing, "git_secret_candidates": git_findings,
              "output": str(args.output.resolve())}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
