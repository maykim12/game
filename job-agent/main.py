"""잡코리아 채용공고 분석 및 자동 입사지원 에이전트 (개인용 MVP)

사용법:
  python main.py login                 # 최초 1회: 브라우저에서 직접 로그인 -> 세션 저장
  python main.py run                   # 테스트 모드 (검색·수집·AI 분석만, 지원 안 함) [기본]
  python main.py run --apply           # 자동 지원 모드
  python main.py probe <공고URL> [--open-apply]   # 화면 구조 저장(셀렉터 점검용, 제출하지 않음)
  python main.py check-company "회사명"           # 지원 금지 회사 판정 확인
"""
from __future__ import annotations

import argparse
import sys

from agent.company import check_company
from agent.config import DATA_DIR, SESSION_DIR, load_env_file, load_profile, load_settings


def main(argv=None):
    ap = argparse.ArgumentParser(description="잡코리아 AI 지원 에이전트")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("login")
    r = sub.add_parser("run")
    r.add_argument("--apply", action="store_true", help="자동 지원 모드 (기본: 테스트 모드)")
    r.add_argument("--reanalyze", action="store_true", help="이전에 분석한 공고도 다시 AI 분석")
    r.add_argument("--headless", action="store_true")
    p = sub.add_parser("probe")
    p.add_argument("url")
    p.add_argument("--open-apply", action="store_true", help="즉시지원 창까지 열어 저장 (제출은 안 함)")
    c = sub.add_parser("check-company")
    c.add_argument("name")
    args = ap.parse_args(argv)

    load_env_file()
    settings = load_settings()

    if args.cmd == "check-company":
        print(check_company([args.name], settings["blocked_companies"]))
        return

    from agent.jobkorea import JobKorea

    if args.cmd == "login":
        with JobKorea(settings, SESSION_DIR, headless=False) as jk:
            jk.interactive_login()
        return

    if args.cmd == "probe":
        with JobKorea(settings, SESSION_DIR) as jk:
            jk.probe(args.url, DATA_DIR / "probe", open_apply=args.open_apply)
        return

    if args.cmd == "run":
        from agent.judge import ClaudeJudge
        from agent.runner import run
        from agent.store import Store

        profile = load_profile()
        if args.apply:
            print("⚠️  자동 지원 모드: 지원 대상 공고에 실제로 입사지원합니다. "
                  f"(1회 최대 {settings['apply']['max_apply_per_run']}건)")
        judge = ClaudeJudge(settings["ai"]["model"], settings["ai"]["effort"], int(settings["ai"]["max_posting_chars"]))
        store = Store(DATA_DIR / "agent.db")
        with JobKorea(settings, SESSION_DIR, headless=True if args.headless else None) as jk:
            run(settings, profile, jk, store, judge, apply_mode=args.apply,
                report_dir=DATA_DIR / "reports", reanalyze=args.reanalyze)


if __name__ == "__main__":
    sys.exit(main())
