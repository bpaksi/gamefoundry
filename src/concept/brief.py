from __future__ import annotations

import json
import re
from typing import Any

from src.model.client import ModelHostClient, ModelHostError

_COLOR_TERMS: frozenset[str] = frozenset(
    {
        "red",
        "crimson",
        "scarlet",
        "orange",
        "amber",
        "yellow",
        "gold",
        "golden",
        "green",
        "emerald",
        "olive",
        "teal",
        "cyan",
        "blue",
        "navy",
        "indigo",
        "purple",
        "violet",
        "magenta",
        "pink",
        "brown",
        "tan",
        "ochre",
        "white",
        "ivory",
        "silver",
        "gray",
        "grey",
        "charcoal",
        "black",
        "obsidian",
        "bronze",
        "copper",
    }
)

_MOOD_TERMS: frozenset[str] = frozenset(
    {
        "dark",
        "grim",
        "eerie",
        "spooky",
        "fierce",
        "ferocious",
        "aggressive",
        "menacing",
        "friendly",
        "cute",
        "playful",
        "whimsical",
        "cozy",
        "calm",
        "serene",
        "heroic",
        "epic",
        "ancient",
        "mysterious",
        "ominous",
        "tense",
        "chaotic",
        "noble",
        "melancholic",
        "vibrant",
        "gritty",
        "weathered",
    }
)

_AUDIO_TERMS: frozenset[str] = frozenset(
    {
        "growl",
        "growling",
        "howl",
        "howling",
        "bark",
        "barking",
        "roar",
        "snarl",
        "hiss",
        "chirp",
        "footstep",
        "footsteps",
        "heavy",
        "metallic",
        "clank",
        "crunch",
        "rumble",
        "ambient",
        "drone",
        "echo",
        "whisper",
        "percussive",
        "synth",
        "orchestral",
        "retro",
        "chiptune",
        "bass",
        "deep",
        "sharp",
        "snappy",
    }
)

_STYLE_TERMS: frozenset[str] = frozenset(
    {
        "pixel",
        "pixel-art",
        "isometric",
        "top-down",
        "side-scroller",
        "painterly",
        "hand-painted",
        "low-poly",
        "voxel",
        "cel-shaded",
        "vector",
        "sketch",
        "realistic",
        "stylized",
        "cartoon",
        "anime",
        "silhouette",
        "sprite",
    }
)

_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "the",
        "more",
        "less",
        "very",
        "make",
        "it",
        "with",
        "and",
        "or",
        "of",
        "in",
        "on",
        "to",
        "for",
        "like",
        "some",
        "add",
        "give",
        "that",
        "this",
        "should",
        "be",
        "look",
        "looks",
        "feel",
        "feels",
    }
)

_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*")
_CLAUSE_SPLIT_RE = re.compile(r"[,;\n]+|\band\b", flags=re.IGNORECASE)
_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", flags=re.DOTALL)


def _dedupe_strings(values: list[str], *, limit: int = 24) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in values:
        cleaned = " ".join(str(raw).strip().split())
        if not cleaned:
            continue
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            result.append(cleaned)
            if len(result) >= limit:
                break
    return result


def _extract_clauses(text: str) -> list[str]:
    clauses: list[str] = []
    for raw in _CLAUSE_SPLIT_RE.split(text):
        cleaned = raw.strip(" .!?:;\"'")
        cleaned = re.sub(
            r"^(?:make\s+it|more|less|add|with|give\s+it|should\s+be)\s+",
            "",
            cleaned,
            flags=re.IGNORECASE,
        ).strip()
        if cleaned:
            clauses.append(cleaned)
    return _dedupe_strings(clauses)


def _extract_keywords(text: str) -> list[str]:
    tokens: list[str] = []
    for raw in _WORD_RE.findall(text):
        low = raw.lower()
        if low in _STOPWORDS:
            continue
        tokens.append(low)
        if "-" in low:
            for part in low.split("-"):
                if part and part not in _STOPWORDS:
                    tokens.append(part)
    return _dedupe_strings(tokens)


def empty_brief(subject: str = "") -> dict[str, Any]:
    return {
        "subject": subject.strip(),
        "traits": [],
        "mood": [],
        "palette": [],
        "audioFeel": [],
        "styleNotes": [],
        "negativeNotes": [],
    }


def heuristic_initial_brief(prompt: str) -> tuple[dict[str, Any], list[str]]:
    cleaned_prompt = " ".join(prompt.strip().split())
    brief = empty_brief(subject=cleaned_prompt)
    merged = heuristic_refine_brief(brief, cleaned_prompt, update_subject=False)
    queries = build_fallback_queries(merged, cleaned_prompt)
    return merged, queries


def heuristic_refine_brief(
    current_brief: dict[str, Any],
    feedback: str,
    *,
    update_subject: bool = False,
) -> dict[str, Any]:
    clauses = _extract_clauses(feedback)
    words = _extract_keywords(feedback)

    traits = list(current_brief.get("traits") or [])
    mood = list(current_brief.get("mood") or [])
    palette = list(current_brief.get("palette") or [])
    audio_feel = list(current_brief.get("audioFeel") or [])
    style_notes = list(current_brief.get("styleNotes") or [])
    negative_notes = list(current_brief.get("negativeNotes") or [])

    for clause in clauses:
        low_clause = clause.lower()
        if low_clause.startswith(("no ", "avoid ", "without ")):
            negative_notes.append(clause)
            continue
        traits.append(clause)

    for word in words:
        if word in _COLOR_TERMS:
            palette.append(word)
        if word in _MOOD_TERMS:
            mood.append(word)
        if word in _AUDIO_TERMS:
            audio_feel.append(word)
        if word in _STYLE_TERMS:
            style_notes.append(word)

    subject = str(current_brief.get("subject") or "").strip()
    if update_subject and not subject and clauses:
        subject = clauses[0]

    return {
        "subject": subject,
        "traits": _dedupe_strings(traits),
        "mood": _dedupe_strings(mood),
        "palette": _dedupe_strings(palette),
        "audioFeel": _dedupe_strings(audio_feel),
        "styleNotes": _dedupe_strings(style_notes),
        "negativeNotes": _dedupe_strings(negative_notes),
    }


def build_fallback_queries(brief: dict[str, Any], latest_text: str = "") -> list[str]:
    queries: list[str] = []
    subject = str(brief.get("subject") or "").strip()
    traits = [str(t) for t in (brief.get("traits") or [])]
    audio_feel = [str(a) for a in (brief.get("audioFeel") or [])]

    if latest_text.strip():
        queries.append(" ".join(latest_text.strip().split()))
    if subject:
        queries.append(subject)
    if subject and traits:
        recent_traits = " ".join(traits[-3:])
        queries.append(f"{subject} {recent_traits}".strip())
    if audio_feel:
        queries.append(" ".join([subject, *audio_feel[:3]]).strip())

    return _dedupe_strings(queries, limit=4)


def _extract_json_object(raw_text: str) -> dict[str, Any] | None:
    stripped = raw_text.strip()
    if not stripped:
        return None
    fenced = _JSON_BLOCK_RE.search(stripped)
    candidate = fenced.group(1) if fenced else stripped
    try:
        parsed = json.loads(candidate)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    start = candidate.find("{")
    end = candidate.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(candidate[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return None
    return None


def _extract_completion_text(response: dict[str, Any]) -> str:
    choices = response.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    first = choices[0]
    if not isinstance(first, dict):
        return ""
    message = first.get("message")
    if isinstance(message, dict) and isinstance(message.get("content"), str):
        return message["content"]
    if isinstance(first.get("text"), str):
        return first["text"]
    return ""


def _merge_brief(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    subject = str(override.get("subject") or base.get("subject") or "").strip()

    def _combine(key: str) -> list[str]:
        existing = [str(item) for item in (base.get(key) or []) if str(item).strip()]
        incoming_raw = override.get(key)
        incoming: list[str] = []
        if isinstance(incoming_raw, list):
            incoming = [str(item) for item in incoming_raw if str(item).strip()]
        elif isinstance(incoming_raw, str) and incoming_raw.strip():
            incoming = [incoming_raw.strip()]
        return _dedupe_strings([*existing, *incoming])

    return {
        "subject": subject,
        "traits": _combine("traits"),
        "mood": _combine("mood"),
        "palette": _combine("palette"),
        "audioFeel": _combine("audioFeel"),
        "styleNotes": _combine("styleNotes"),
        "negativeNotes": _combine("negativeNotes"),
    }


async def plan_concept_turn(
    model_client: ModelHostClient | None,
    *,
    current_brief: dict[str, Any] | None,
    user_text: str,
    reference_context: str = "",
) -> tuple[dict[str, Any], list[str], bool, str | None]:
    """Build or refine a structured concept brief and search queries.

    Uses the local model host (`gameart-prompt`) when available and falls back
    cleanly to deterministic keyword extraction if the model host is offline or
    returns invalid output.
    """
    if current_brief is None:
        fallback_brief, fallback_queries = heuristic_initial_brief(user_text)
        mode = "initial"
    else:
        fallback_brief = heuristic_refine_brief(current_brief, user_text)
        fallback_queries = build_fallback_queries(fallback_brief, user_text)
        mode = "refine"

    if model_client is None:
        return fallback_brief, fallback_queries, False, "model client not configured"

    instruction = (
        "Return ONLY a JSON object with keys: "
        "subject (string), traits (string[]), mood (string[]), palette (string[]), "
        "audioFeel (string[]), styleNotes (string[]), negativeNotes (string[]), "
        "searchQueries (string[], 2 to 4 concise multi-modal search queries covering "
        "visual art and sound/SFX references)."
    )
    user_payload: dict[str, Any] = {
        "mode": mode,
        "currentBrief": current_brief or empty_brief(),
        "input": user_text,
    }
    if reference_context.strip():
        user_payload["localReferenceContext"] = reference_context.strip()

    try:
        response = await model_client.chat_completions(
            {
                "model": "gameart-prompt",
                "messages": [
                    {"role": "system", "content": instruction},
                    {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
                ],
                "temperature": 0.2,
            }
        )
    except ModelHostError as exc:
        return fallback_brief, fallback_queries, False, exc.message

    content = _extract_completion_text(response)
    parsed = _extract_json_object(content)
    if parsed is None:
        return (
            fallback_brief,
            fallback_queries,
            False,
            "model host returned non-JSON brief response; used keyword fallback",
        )

    merged_brief = _merge_brief(fallback_brief, parsed)
    raw_queries = parsed.get("searchQueries")
    model_queries = (
        _dedupe_strings([str(q) for q in raw_queries], limit=4)
        if isinstance(raw_queries, list)
        else []
    )
    queries = model_queries if model_queries else fallback_queries
    return merged_brief, queries, True, None


def synthesize_fallback_prompts(
    brief: dict[str, Any],
    pinned_assets: list[dict[str, Any]],
) -> dict[str, Any]:
    subject = str(brief.get("subject") or "game asset concept").strip()
    traits = [str(t) for t in (brief.get("traits") or [])]
    mood = [str(m) for m in (brief.get("mood") or [])]
    palette = [str(p) for p in (brief.get("palette") or [])]
    audio_feel = [str(a) for a in (brief.get("audioFeel") or [])]
    style_notes = [str(s) for s in (brief.get("styleNotes") or [])]
    negative_notes = [str(n) for n in (brief.get("negativeNotes") or [])]

    image_parts = [subject]
    if traits:
        image_parts.append(", ".join(traits))
    if palette:
        image_parts.append(f"color palette featuring {', '.join(palette)}")
    if mood:
        image_parts.append(f"{', '.join(mood)} mood")
    if style_notes:
        image_parts.append(", ".join(style_notes))
    image_parts.append("clear silhouette, game-ready concept art, clean lighting")

    image_refs = [a["title"] for a in pinned_assets if a.get("modality") == "image"]
    if image_refs:
        image_parts.append(f"inspired by references: {', '.join(image_refs[:3])}")

    audio_parts = [f"Game audio and SFX for {subject}"]
    if audio_feel:
        audio_parts.append(", ".join(audio_feel))
    if mood:
        audio_parts.append(f"{', '.join(mood)} atmosphere")
    audio_refs = [a["title"] for a in pinned_assets if a.get("modality") in {"sfx", "audio"}]
    if audio_refs:
        audio_parts.append(f"reference cues: {', '.join(audio_refs[:3])}")

    negatives = _dedupe_strings(
        [*negative_notes, "blurry", "watermark", "text overlay", "cluttered background"]
    )

    return {
        "imagePrompt": "; ".join(part for part in image_parts if part),
        "negativePrompt": ", ".join(negatives),
        "audioPrompt": "; ".join(part for part in audio_parts if part),
        "styleNotes": style_notes or ["distinct silhouette", "readable focal accents"],
    }


async def generate_sample_prompts(
    model_client: ModelHostClient | None,
    *,
    brief: dict[str, Any],
    pinned_assets: list[dict[str, Any]],
    reference_matches: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], bool, str | None]:
    fallback = synthesize_fallback_prompts(brief, pinned_assets)
    if model_client is None:
        return fallback, False, "model client not configured"

    instruction = (
        "Return ONLY a JSON object with keys: "
        "imagePrompt (string, concise production-ready prompt for an image generator), "
        "negativePrompt (string, comma-separated items to avoid), "
        "audioPrompt (string, concise SFX/audio direction prompt), "
        "styleNotes (string[], key visual/silhouette/material callouts)."
    )
    ref_summary = [
        {
            "id": a.get("id"),
            "title": a.get("title"),
            "modality": a.get("modality"),
            "tags": (a.get("tags") or [])[:6],
        }
        for a in pinned_assets
    ]
    user_payload: dict[str, Any] = {
        "brief": brief,
        "pinnedReferences": ref_summary,
    }
    if reference_matches:
        user_payload["localReferences"] = [
            {
                "collection": r.get("collection"),
                "path": r.get("path"),
                "title": r.get("title"),
                "modality": r.get("modality"),
                "snippet": str(r.get("snippet") or r.get("summary") or "")[:300],
            }
            for r in reference_matches[:5]
        ]

    try:
        response = await model_client.chat_completions(
            {
                "model": "gameart-prompt",
                "messages": [
                    {"role": "system", "content": instruction},
                    {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
                ],
                "temperature": 0.3,
            }
        )
    except ModelHostError as exc:
        return fallback, False, exc.message

    parsed = _extract_json_object(_extract_completion_text(response))
    if parsed is None:
        return (
            fallback,
            False,
            "model host returned non-JSON sample prompts; used deterministic fallback",
        )

    image_prompt = str(parsed.get("imagePrompt") or "").strip() or fallback["imagePrompt"]
    negative_prompt = str(parsed.get("negativePrompt") or "").strip() or fallback["negativePrompt"]
    audio_prompt = str(parsed.get("audioPrompt") or "").strip() or fallback["audioPrompt"]
    raw_style = parsed.get("styleNotes")
    style_notes = (
        _dedupe_strings([str(s) for s in raw_style])
        if isinstance(raw_style, list) and raw_style
        else fallback["styleNotes"]
    )
    return (
        {
            "imagePrompt": image_prompt,
            "negativePrompt": negative_prompt,
            "audioPrompt": audio_prompt,
            "styleNotes": style_notes,
        },
        True,
        None,
    )
