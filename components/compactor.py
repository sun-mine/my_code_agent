import json
import time
from pathlib import Path

def _json_value(value):
    dump = getattr(value, "model_dump", None)
    return dump(mode="json", exclude_none=True) if dump else str(value)


def estimate_tokens(payload) -> int:
    return (len(json.dumps(payload, ensure_ascii=False, default=_json_value).encode("utf-8")) + 3) // 4


def compact_tool_inputs(messages: list, keep: int = 5) -> list:
    """Shorten old tool inputs in the request view while retaining original history."""
    calls = [
        (message_index, block_index, block)
        for message_index, message in enumerate(messages)
        if message["role"] == "assistant" and isinstance(message.get("content"), list)
        for block_index, block in enumerate(message["content"])
        if getattr(block, "type", None) == "tool_use"
    ]
    compacted = list(messages)
    updated = {}
    for message_index, block_index, block in calls[:-keep]:
        shortened = {
            key: (
                f"{value[:160]}\n[Omitted {len(value) - 160} characters from historical tool input]"
                if isinstance(value, str) and len(value) > 512 else value
            )
            for key, value in block.input.items()
        }
        if shortened == block.input:
            continue
        if message_index not in updated:
            content = list(messages[message_index]["content"])
            updated[message_index] = content
            compacted[message_index] = {**messages[message_index], "content": content}
        updated[message_index][block_index] = {
            "type": "tool_use", "id": block.id, "name": block.name, "input": shortened,
        }
    return compacted

def microcompact(messages: list):
    """Lightweight compaction: trim old tool results to keep context lean.

    Keeps the last 5 tool results intact (not 3) to preserve decision context.
    Truncates older results to 200 chars instead of clearing them entirely,
    so the model still knows what happened.
    """
    indices = []
    for msg in messages:
        if msg["role"] == "user" and isinstance(msg.get("content"), list):
            for part in msg["content"]:
                if isinstance(part, dict) and part.get("type") == "tool_result":
                    indices.append(part)
    if len(indices) <= 5:
        return
    for part in indices[:-5]:
        if isinstance(part.get("content"), str) and len(part["content"]) > 200:
            part["content"] = part["content"][:200] + f"\n...[truncated {len(part['content']) - 200} chars]"

def auto_compact(client, model, messages: list, *, token_budget=None, on_usage=None) -> list:
    """Structured compaction: summarize older turns, keep recent ones intact.

    Strategy:
    1. Save full transcript to disk
    2. Build a structured summary prompt that extracts: key decisions,
       files modified, pending tasks, and errors encountered
    3. Keep the last 3 message turns (user + assistant pairs) intact
    4. Return: 1 summary user message + last 3 turns
    """
    transcript_dir = getattr(client, "_transcript_dir", Path(".") / ".transcripts")
    transcript_dir.mkdir(exist_ok=True)
    path = transcript_dir / f"transcript_{int(time.time())}.jsonl"
    with open(path, "w") as f:
        for msg in messages:
            f.write(json.dumps(msg, default=str) + "\n")

    # Split: last 3 turns (6 messages = 3 user+assistant pairs + any tool results)
    keep = min(6, len(messages))
    recent = messages[-keep:]
    older = messages[:-keep] if len(messages) > keep else []

    if not older:
        return messages

    # Build structured summary of older turns
    older_json = json.dumps(older, default=str)[-60000:]
    summary_prompt = (
        "Summarize the conversation below as a structured record for continuity. "
        "Output STRICTLY in this format:\n\n"
        "**Goal:** <one sentence — what the user wants>\n"
        "**Decisions:** <key decisions made, comma-separated>\n"
        "**Files:** <files that were read or modified>\n"
        "**Pending:** <any unfinished tasks>\n"
        "**Errors:** <any errors encountered>\n\n"
        f"Conversation:\n{older_json}"
    )
    summary_messages = [{"role": "user", "content": summary_prompt}]
    if token_budget is not None and estimate_tokens(summary_messages) + 600 > token_budget:
        return messages
    try:
        resp = client.messages.create(
            model=model,
            messages=summary_messages,
            max_tokens=600,
        )
    except Exception:
        return messages
    if on_usage:
        on_usage(getattr(resp, "usage", None))
    if not resp.content or not getattr(resp.content[0], "text", "").strip():
        return messages
    summary = resp.content[0].text.strip()

    # Return: summary + recent turns
    return [
        {"role": "user", "content": f"[Compacted. Transcript: {path}]\n{summary}"},
        *recent,
    ]