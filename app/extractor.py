"""Phase 2 - Text extractor: meeting notes -> structured tasks.

Two strategies behind one function:
  1. Rule-based (default): deterministic, free, works offline, easy to explain and test.
  2. LLM (optional): if GEMINI_API_KEY is set and mode="llm", the model returns JSON; any failure falls back to rules.
"""
import os, re, json, datetime as dt

WEEKDAYS = ["monday","tuesday","wednesday","thursday","friday","saturday","sunday"]
MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan","feb","mar","apr","may","jun","jul","aug","sep","oct","nov","dec"])}

def parse_date(text: str, today: dt.date) -> str | None:
    t = text.lower()
    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", t)
    if m:
        return m.group(0)
    if re.search(r"\b(today|eod|end of day|by tonight)\b", t):
        return today.isoformat()
    if "tomorrow" in t:
        return (today + dt.timedelta(days=1)).isoformat()
    if re.search(r"end of (the )?week|\beow\b", t):
        return (today + dt.timedelta(days=(4 - today.weekday()) % 7)).isoformat()
    if re.search(r"end of (the )?month|\beom\b", t):
        nxt = (today.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
        return (nxt - dt.timedelta(days=1)).isoformat()
    m = re.search(r"next week", t)
    if m:
        return (today + dt.timedelta(days=7 - today.weekday())).isoformat()
    m = re.search(r"\b(next\s+)?(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", t)
    if m:
        target = WEEKDAYS.index(m.group(2))
        delta = (target - today.weekday()) % 7 or 7
        if m.group(1):
            delta += 7 if delta < 7 and (target > today.weekday()) is False else 0
        return (today + dt.timedelta(days=delta)).isoformat()
    m = re.search(r"\bin\s+(\d+)\s+(day|week)s?\b", t)
    if m:
        n = int(m.group(1)) * (7 if m.group(2) == "week" else 1)
        return (today + dt.timedelta(days=n)).isoformat()
    # "25 Dec", "Dec 25", "25th December"
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3})[a-z]*\b", t) or \
        re.search(r"\b([a-z]{3})[a-z]*\s+(\d{1,2})(?:st|nd|rd|th)?\b", t)
    if m:
        a, b = m.groups()
        day, mon = (int(a), b) if a.isdigit() else (int(b), a)
        if mon in MONTHS and 1 <= day <= 31:
            try:
                d = dt.date(today.year, MONTHS[mon], day)
                if d < today - dt.timedelta(days=30):
                    d = d.replace(year=today.year + 1)
                return d.isoformat()
            except ValueError:
                pass
    return None

# Verbs / cues that signal a commitment
CUES = r"(will|to|should|needs? to|must|shall|going to|has to|agreed to|volunteered to|takes?|owns?|responsible for|please)"
ACTION_PREFIX = re.compile(r"^\s*(?:[-*•\d.)\s]*)(action(?: item)?s?|todo|to-do|task|follow[- ]?up|a/i|ai)\s*[:\-–]\s*", re.I)
NAME = r"([A-Z][a-z]+(?:\s[A-Z][a-z]+)?)"
PATTERNS = [
    re.compile(rf"^{NAME}\s+(?:will|to|should|needs to|must|shall|is going to|has to|agreed to|volunteered to|can you|please)\s+(.+)$"),
    re.compile(rf"^@{NAME}\s*[:\-–]?\s*(.+)$"),
    re.compile(rf"^(.+?)\s*[\-–(\[]\s*(?:owner:?\s*)?@?{NAME}[)\]]?\s*(?:[-,]|$)(.*)$"),
    re.compile(rf"^{NAME}\s*[-–:]\s+(.+)$"),          # "Rahul - set up CI caching"
]
HIGH = re.compile(r"\b(urgent(?:ly)?|asap|critical|high priority|blocker|immediately|p0|p1)\b", re.I)
LOW = re.compile(r"\b(low priority|nice to have|whenever|if time|p3)\b", re.I)
STOP_OWNERS = {"The","We","This","That","It","They","All","Team","Everyone","Next","Action","Todo","Task","Monday","Tuesday",
               "Wednesday","Thursday","Friday","Saturday","Sunday","January","February","March","April","June","July",
               "August","September","October","November","December","Decision","Agenda","Notes"}

def _clean_title(s: str) -> str:
    s = re.sub(r"\s*\((?:by|due|deadline)[^)]*\)", "", s, flags=re.I)
    s = re.sub(r"\b(by|before|due(?: on)?|on|until)\s+(end of (?:the )?(?:day|week|month)|eod|eow|eom|today|tomorrow|next\s+\w+|\w+day|\d{4}-\d{2}-\d{2}|\d{1,2}(?:st|nd|rd|th)?\s+\w{3,9}|\w{3,9}\s+\d{1,2}(?:st|nd|rd|th)?)\b.*$", "", s, flags=re.I)
    s = re.sub(HIGH, "", s)
    s = re.sub(r"\s{2,}", " ", s).strip(" .,-–;:")
    return s[:1].upper() + s[1:] if s else s

def _split_units(notes: str) -> list[str]:
    units = []
    for line in notes.splitlines():
        line = line.strip()
        if not line:
            continue
        # split a long line into sentences, but keep bullets whole
        parts = re.split(r"(?<=[.!?])\s+(?=[A-Z@])", line) if len(line) > 90 else [line]
        units.extend(p.strip() for p in parts if p.strip())
    return units

def extract_rules(notes: str, known_users: list[str] | None = None, today: dt.date | None = None) -> list[dict]:
    today = today or dt.date.today()
    known = {n.lower(): n for n in (known_users or [])}
    first_names = {n.split()[0].lower(): n for n in (known_users or [])}
    tasks, seen = [], set()
    for unit in _split_units(notes):
        had_prefix = bool(ACTION_PREFIX.match(unit))
        body = ACTION_PREFIX.sub("", unit).lstrip("-*•0123456789.) ").strip()
        owner, title = None, None
        for i, pat in enumerate(PATTERNS):
            m = pat.match(body)
            if not m:
                continue
            if i == 2:
                title, owner = m.group(1), m.group(2)
            else:
                owner, title = m.group(1), m.group(2)
            if owner.split()[0] in STOP_OWNERS:
                owner, title = None, None
                continue
            break
        if not title:
            if not had_prefix:
                continue
            title = body
            m = re.search(r"\b(?:owner|assigned to|assignee)[:\s]+@?" + NAME, body)
            if m:
                owner = m.group(1)
        # Without a cue or an explicit action prefix, an "X verb..." sentence is not a task
        if not had_prefix and owner and not re.match(CUES, body.split(None, 1)[1] if " " in body else "", re.I) \
                and not re.match(r"^@", body) and not PATTERNS[2].match(body):
            if not re.search(r"\b(by|before|due|deadline)\b", body, re.I):
                continue
        deadline = parse_date(unit, today)
        priority = "high" if HIGH.search(unit) else "low" if LOW.search(unit) else "medium"
        title = _clean_title(title)
        if len(title) < 4 or title.lower() in seen:
            continue
        seen.add(title.lower())
        owner_name = owner or ""
        if owner:
            key = owner.lower()
            owner_name = known.get(key) or first_names.get(key.split()[0]) or owner
        tasks.append({"title": title, "owner_name": owner_name, "deadline": deadline,
                      "priority": priority, "status": "todo", "source_text": unit})
    return tasks

def _llm_prompt(notes, known_users, today):
    return (f"Today is {today.isoformat()}. Team members: {', '.join(known_users) or 'unknown'}.\n"
            "Extract every action item from these meeting notes. Return ONLY a JSON array of objects with keys: "
            "title (short imperative), owner_name (string, '' if none), deadline (YYYY-MM-DD or null), "
            "priority (low|medium|high), source_text (the original sentence). Ignore decisions and discussion that are not tasks.\n\nNOTES:\n" + notes)

def _call_gemini(prompt: str) -> str:
    import httpx
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", timeout=40,
                   headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
                   json={"contents": [{"parts": [{"text": prompt}]}],
                         "generationConfig": {"responseMimeType": "application/json", "temperature": 0}})
    r.raise_for_status()
    return r.json()["candidates"][0]["content"]["parts"][0]["text"]

def llm_available() -> bool:
    return bool(os.getenv("GEMINI_API_KEY"))

def parse_llm_json(txt: str) -> list[dict]:
    data = json.loads(txt[txt.index("["): txt.rindex("]") + 1])
    out = []
    for d in data:
        if not d.get("title"):
            continue
        dl = d.get("deadline")
        out.append({"title": str(d["title"]).strip()[:300], "owner_name": d.get("owner_name") or "",
                    "deadline": dl if isinstance(dl, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", dl) else None,
                    "priority": d.get("priority") if d.get("priority") in ("low", "medium", "high") else "medium",
                    "status": "todo", "source_text": d.get("source_text", "")})
    return out

def extract_llm(notes: str, known_users: list[str], today: dt.date) -> list[dict] | None:
    """Gemini extraction. Returns None on any failure so the caller falls back to the rule-based extractor."""
    if not llm_available():
        return None
    try:
        return parse_llm_json(_call_gemini(_llm_prompt(notes, known_users, today)))
    except Exception:
        return None

def extract(notes: str, known_users: list[str] | None = None, mode: str = "rules", today: dt.date | None = None):
    today = today or dt.date.today()
    if mode == "llm":
        res = extract_llm(notes, known_users or [], today)
        if res is not None:
            return res, "llm"
    return extract_rules(notes, known_users, today), "rules"
