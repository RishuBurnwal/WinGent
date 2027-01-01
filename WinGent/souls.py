"""Soul profiles (agent persona / instruction layers) management.

A soul is a markdown instruction profile. The built-in "Default Soul" is the
shipped WinGent system prompt (pristine copy under WinGent/default_souls/);
it can be edited (an override is kept in WinGent_data/souls/default.md) and
restored to the original. Extra souls are stored in WinGent_data/souls/<id>.md.

The active soul is remembered in WinGent_data/souls/_active.txt (default:
"default"). When the active soul differs from the unmodified default, the UI
run prepends its text to the task it sends to the agent (service.py
_soul_prefix), so the selected persona applies to every run.
"""

import re
import uuid
from pathlib import Path

from WinGent import data_root, skills_platform, default_skills, skills_dir

DEFAULT_SOUL_ID = "default"
DEFAULT_SOUL_NAME = "Default Soul"


def _platform():
    return skills_platform()


def souls_dir():
    d = data_root() / "souls"
    d.mkdir(parents=True, exist_ok=True)
    return d


def default_prompt_path():
    """Pristine shipped default prompt for this platform."""
    return Path(__file__).resolve().parent / "default_souls" / _platform() / "system_prompt.md"


def default_soul_content():
    try:
        return default_prompt_path().read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def _override_path():
    return souls_dir() / f"{DEFAULT_SOUL_ID}.md"


def _active_path():
    return souls_dir() / "_active.txt"


def _soul_files():
    return sorted((p for p in souls_dir().glob("*.md") if p.name != f"{DEFAULT_SOUL_ID}.md"),
                  key=lambda p: p.name.lower())


def _name_of(path, content):
    first = (content or "").splitlines()[0].strip() if content else ""
    if first.startswith("# "):
        return first[2:].strip() or path.stem
    return path.stem.replace("_", " ").strip() or path.stem


def active_soul_id():
    try:
        val = _active_path().read_text(encoding="utf-8").strip()
    except Exception:
        val = ""
    if not val:
        return DEFAULT_SOUL_ID
    if val == DEFAULT_SOUL_ID:
        return val
    return val if (souls_dir() / f"{val}.md").is_file() else DEFAULT_SOUL_ID


def set_active_soul(soul_id):
    sid = str(soul_id or DEFAULT_SOUL_ID).strip()
    if sid != DEFAULT_SOUL_ID and not (souls_dir() / f"{sid}.md").is_file():
        raise ValueError("Unknown soul")
    _active_path().write_text(sid, encoding="utf-8")
    return sid


def _entry(sid, name, content, builtin=False, overridden=False):
    return {
        "id": sid,
        "name": name,
        "content": content,
        "builtin": builtin,
        "overridden": overridden,
        "active": sid == active_soul_id(),
    }


def get_soul(soul_id):
    sid = str(soul_id or "").strip()
    active = active_soul_id()
    if sid == DEFAULT_SOUL_ID:
        override = _override_path()
        if override.is_file():
            return _entry(DEFAULT_SOUL_ID, DEFAULT_SOUL_NAME,
                          override.read_text(encoding="utf-8", errors="replace"),
                          builtin=True, overridden=True) | {"active": active == DEFAULT_SOUL_ID}
        return _entry(DEFAULT_SOUL_ID, DEFAULT_SOUL_NAME, default_soul_content(),
                      builtin=True) | {"active": active == DEFAULT_SOUL_ID}
    p = souls_dir() / f"{sid}.md"
    if not sid or "/" in sid or "\\" in sid or not p.is_file():
        return None
    content = p.read_text(encoding="utf-8", errors="replace")
    return _entry(sid, _name_of(p, content), content) | {"active": active == sid}


def list_souls():
    """Default soul first, then custom souls (name order)."""
    out = [get_soul(DEFAULT_SOUL_ID)]
    for p in _soul_files():
        content = p.read_text(encoding="utf-8", errors="replace")
        out.append(_entry(p.stem, _name_of(p, content), content) | {"active": active_soul_id() == p.stem})
    return out


def _slug(name):
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", (name or "").strip().lower()).strip("_-")
    return stem[:40]


def save_soul(soul_id, name, content):
    """Create or update a soul. The default soul's edit is stored as override."""
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Soul text is required")
    name = str(name or "").strip()
    sid = str(soul_id or "").strip()
    if not name and not sid:
        raise ValueError("Soul name is required")
    if len(name) > 80:
        raise ValueError("Soul name is too long")
    if sid == DEFAULT_SOUL_ID:
        _override_path().write_text(content, encoding="utf-8")
        return get_soul(DEFAULT_SOUL_ID)
    if not sid:
        base = _slug(name) or ("soul_" + uuid.uuid4().hex[:6])
        sid = base
        n = 2
        while (souls_dir() / f"{sid}.md").exists():
            sid = f"{base}_{n}"
            n += 1
    elif "/" in sid or "\\" in sid or sid.startswith("_"):
        raise ValueError("Invalid soul id")
    body = content if str(content).lstrip().startswith("# ") else f"# {name}\n\n{content}"
    (souls_dir() / f"{sid}.md").write_text(body, encoding="utf-8")
    return get_soul(sid)


def delete_soul(soul_id):
    """Delete a custom soul; for the default soul remove its override (restore)."""
    sid = str(soul_id or "").strip()
    if sid == DEFAULT_SOUL_ID:
        p = _override_path()
        existed = p.is_file()
        if existed:
            p.unlink()
        return {"restored": existed, "id": DEFAULT_SOUL_ID}
    p = souls_dir() / f"{sid}.md"
    if not sid or "/" in sid or "\\" in sid or not p.is_file():
        raise ValueError("Unknown soul")
    p.unlink()
    if active_soul_id() == sid:
        _active_path().write_text(DEFAULT_SOUL_ID, encoding="utf-8")
    return {"deleted": True, "id": sid}


SKILL_DESC_CHARS = 120
SKILLS_TOTAL_CHARS = 3000
SKILLS_MAX_ITEMS = 60


def active_soul_text():
    """Full system-prompt text of the active soul (default, edited default or custom)."""
    soul = get_soul(active_soul_id())
    content = (soul or {}).get("content") or ""
    if content.strip():
        return content
    return default_soul_content()


def _skill_description(text, filename):
    """One short line describing a skill, always bounded to SKILL_DESC_CHARS."""
    desc = ""
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("```"):
            continue
        line = re.sub(r"<[^>]+>", " ", line)
        line = re.sub(r"\s+", " ", line).strip()
        if line:
            desc = line
            break
    if not desc:
        desc = Path(filename or "").stem.replace("_", " ").strip() or "Skill guide"
    if len(desc) > SKILL_DESC_CHARS:
        desc = desc[:SKILL_DESC_CHARS - 1].rstrip() + "…"
    return desc


def skills_catalog_text():
    """Bounded skills index: '<name>: <short description>' lines for the active
    platform (shipped defaults + user skills, removed defaults left out).
    The total is capped so the prompt context never grows out of bounds.
    """
    try:
        plat = _platform()
        entries = []
        defaults = default_skills(plat) or {}
        docs = {}
        for name, text in defaults.items():
            if str(name).lower().endswith(".md"):
                docs[str(name)] = text
        try:
            folder = skills_dir(plat)
            for p in sorted(folder.glob("*.md"), key=lambda x: x.name.lower()):
                try:
                    docs[p.name] = p.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    continue
        except Exception:
            pass
        for name in sorted(docs, key=str.lower):
            label = name[:-3] if name.lower().endswith(".md") else name
            entries.append((label, _skill_description(docs[name], name)))
        lines, total = [], 0
        for label, desc in entries[:SKILLS_MAX_ITEMS]:
            line = f"- {label}: {desc}"
            if total + len(line) + 1 > SKILLS_TOTAL_CHARS:
                break
            lines.append(line)
            total += len(line) + 1
        return "\n".join(lines)
    except Exception:
        return ""


def build_run_prompt():
    """The system prompt a run receives: the active soul text plus a short,
    length-capped skills index (name + description) so the agent knows which
    skills exist and can use them when the task needs one."""
    soul = (active_soul_text() or "").strip()
    skills = skills_catalog_text()
    if not skills:
        return soul
    block = ("\n\n<available_skills>\n"
             "These skills are how-to guides. The matching guide is loaded automatically "
             "when its app or site is in front. When a task matches one, open its target "
             "app/site so the full guide is applied.\n"
             f"{skills}\n</available_skills>")
    return soul + block


def soul_for_run():
    """(id, name, content) of the soul to apply to a run, or None when the
    unmodified default is active (the shipped prompt already applies)."""
    sid = active_soul_id()
    if sid == DEFAULT_SOUL_ID:
        override = _override_path()
        if not override.is_file():
            return None
        content = override.read_text(encoding="utf-8", errors="replace").strip()
        if not content or content == default_soul_content().strip():
            return None
        return (DEFAULT_SOUL_ID, DEFAULT_SOUL_NAME, content)
    soul = get_soul(sid)
    if not soul or not (soul.get("content") or "").strip():
        return None
    return (sid, soul.get("name") or sid, soul["content"].strip())
