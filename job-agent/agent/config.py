"""설정 로드. 개인 정보(settings.yaml, profile.md)는 코드와 분리되어 gitignore 된다."""
from __future__ import annotations

import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
SESSION_DIR = ROOT / ".session"

DEFAULTS = {
    "search": {"keywords": [], "max_pages_per_keyword": 1, "max_jobs_per_run": 20},
    "filters": {"exclude_title_keywords": []},
    "apply": {"resume_title": "", "max_apply_per_run": 3, "min_score": 70},
    "blocked_companies": [],
    "ai": {"model": "claude-opus-5-5", "effort": "medium", "max_posting_chars": 15000},
    "browser": {"headless": False, "delay_sec": [3, 6], "executable_path": ""},
    "jobkorea": {
        "base_url": "https://www.jobkorea.co.kr",
        "search_path": "/Search/?stext={kw}&tabType=recruit&Page_No={page}",
        "detail_path": "/Recruit/GI_Read/{gi_no}",
        "applied_list_path": "",
    },
}


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


def load_env_file(path: Path = ROOT / ".env") -> None:
    """아주 단순한 .env 로더 (KEY=VALUE). 이미 설정된 환경변수는 덮어쓰지 않는다."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def load_settings(path: Path | None = None) -> dict:
    path = path or CONFIG_DIR / "settings.yaml"
    if not path.exists():
        raise SystemExit(
            f"설정 파일이 없습니다: {path}\n"
            "  cp config/settings.example.yaml config/settings.yaml 후 내용을 채워 주세요."
        )
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    return _merge(DEFAULTS, raw)


def load_profile(path: Path | None = None) -> str:
    path = path or CONFIG_DIR / "profile.md"
    if not path.exists():
        raise SystemExit(
            f"프로필 파일이 없습니다: {path}\n"
            "  cp config/profile.example.md config/profile.md 후 내용을 채워 주세요."
        )
    return path.read_text(encoding="utf-8")
