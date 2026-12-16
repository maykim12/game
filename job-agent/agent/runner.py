"""검색 -> 수집 -> AI 판단 -> (자동 지원) -> 결과 저장 파이프라인."""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from pathlib import Path

from .company import BLOCKED, CLEAR, check_company
from .jobkorea import JobKorea, StopAgent
from .judge import Judgement, decide
from .store import Store


def blocked_names(settings: dict) -> list[str]:
    names = []
    for e in settings["blocked_companies"] or []:
        if isinstance(e, str):
            names.append(e)
        else:
            names += [e.get("name", ""), *(e.get("aliases") or [])]
    return [n for n in names if n]


def run(settings: dict, profile: str, jk: JobKorea, store: Store, judge, apply_mode: bool,
        report_dir: Path, reanalyze: bool = False, log=print) -> dict:
    started = datetime.now()
    counts = Counter()
    rows: list[dict] = []
    notes: list[str] = []
    stopped = ""

    # ---- 자동 지원 사전 점검 ----
    if apply_mode:
        if not settings["blocked_companies"]:
            apply_mode = False
            notes.append("재직 회사(지원 금지) 목록이 비어 있어 자동 지원을 시작하지 않았습니다. 테스트 모드로 진행.")
        elif not settings["apply"]["resume_title"]:
            apply_mode = False
            notes.append("apply.resume_title(사용할 이력서) 미설정 - 테스트 모드로 진행.")
    site_applied: set[str] = set()
    try:
        logged_in = jk.is_logged_in()
        if not logged_in:
            notes.append("잡코리아 로그인 상태가 아닙니다. (python main.py login)")
            if apply_mode:
                apply_mode = False
                notes.append("로그인되지 않아 자동 지원을 하지 않았습니다.")
        if apply_mode:
            try:
                site_applied = jk.applied_ids()
                log(f"잡코리아 기존 지원 내역: {len(site_applied)}건 확인")
            except StopAgent:
                raise
            except Exception as e:
                apply_mode = False
                notes.append(f"잡코리아 지원 내역을 확인하지 못해 자동 지원을 중단했습니다: {e}")
        for n in notes:
            log("! " + n)
        log(f"실행 모드: {'자동 지원' if apply_mode else '테스트(지원하지 않음)'}")

        # ---- 검색 ----
        jobs: dict[str, dict] = {}
        for kw in settings["search"]["keywords"]:
            for j in jk.search(kw, int(settings["search"]["max_pages_per_keyword"])):
                jobs.setdefault(j["gi_no"], j)
        job_list = list(jobs.values())[: int(settings["search"]["max_jobs_per_run"])]
        counts["검색"] = len(jobs)
        log(f"검색 결과 {len(jobs)}건 중 {len(job_list)}건 분석")

        bnames = blocked_names(settings)
        to_apply: list[dict] = []

        # ---- 수집 + 판단 ----
        for i, job in enumerate(job_list, 1):
            gi = job["gi_no"]
            if gi in site_applied or store.already_applied(gi):
                counts["이미 지원"] += 1
                rows.append(_row(job, store.get(gi), "이미 지원", "잡코리아/에이전트 지원 이력 존재"))
                continue
            cached = store.get(gi)
            if cached and cached.get("ai_json") and cached.get("detail_json") and not reanalyze:
                detail, ai = cached["detail_json"], Judgement(**cached["ai_json"])
                log(f"[{i}/{len(job_list)}] (캐시) {ai.company_name} | {ai.title[:40]}")
            else:
                log(f"[{i}/{len(job_list)}] 상세 수집: {job['url']}")
                try:
                    detail = jk.fetch_detail(job)
                except StopAgent:
                    raise
                except Exception as e:
                    counts["실패"] += 1
                    rows.append(_row(job, None, "수집 실패", str(e)[:200]))
                    log(f"    수집 실패: {e}")
                    continue
                if detail.get("already_applied_on_site"):
                    store.upsert(gi, url=job["url"], title=detail["title"], keyword=job.get("keyword"))
                    store.set_apply_status(gi, "duplicate", "공고 화면에 지원 완료 표시")
                    counts["이미 지원"] += 1
                    rows.append(_row(job, store.get(gi), "이미 지원", "공고 화면에 지원 완료 표시"))
                    continue
                # 명백한 재직 회사는 AI 호출 전에 제외 (비용 절감)
                st, why = check_company(detail["company_candidates"], settings["blocked_companies"])
                if st == BLOCKED:
                    ai = _stub_ai(detail, why)
                else:
                    ai = judge(profile, bnames, detail)
                counts["분석"] += 1
                store.upsert(gi, url=job["url"], title=ai.title or detail["title"], company=ai.company_name,
                             keyword=job.get("keyword"),
                             detail_json={k: v for k, v in detail.items() if k != "text"} | {"text": detail["text"][:30000]},
                             ai_json=ai.model_dump())
            decision, reasons = decide(detail, ai, settings)
            store.upsert(gi, decision=decision, score=ai.score, reasons=reasons)
            label = {"apply": "지원 대상", "skip": "제외", "hold": "보류"}[decision]
            counts[label] += 1
            log(f"    -> {label} ({ai.score}) {ai.company_name}: {' / '.join(reasons)[:120]}")
            row = _row(job, store.get(gi), label, " / ".join(reasons))
            rows.append(row)
            if decision == "apply":
                to_apply.append({"job": job, "detail": detail, "ai": ai, "row": row})

        # ---- 자동 지원 ----
        if apply_mode:
            limit = int(settings["apply"]["max_apply_per_run"])
            for item in to_apply[:limit]:
                job, detail, ai, row = item["job"], item["detail"], item["ai"], item["row"]
                gi = job["gi_no"]
                # 지원 직전 재확인: 금지 회사 / 중복
                st, why = check_company([*detail["company_candidates"], ai.company_name], settings["blocked_companies"])
                if st != CLEAR or ai.blocked_company_suspected:
                    row["결과"] = "지원 중단"
                    row["사유"] = f"지원 직전 재확인: {why or '재직 회사 의심'}"
                    counts["보류"] += 1
                    continue
                if gi in site_applied or store.already_applied(gi):
                    row["결과"] = "이미 지원"
                    continue
                log(f"지원 시도: {ai.company_name} | {ai.title[:40]}")
                try:
                    status, msg = jk.apply(job["url"], settings["apply"]["resume_title"],
                                           before_submit=lambda: store.set_apply_status(gi, "attempted", "제출 버튼 클릭"))
                except StopAgent:
                    raise
                except Exception as e:
                    # 제출 전 예외면 attempted 기록이 없으므로 'failed'. 제출 후 예외면 unknown 으로 남긴다.
                    cur = store.get(gi) or {}
                    status = "unknown" if cur.get("apply_status") == "attempted" else "failed"
                    msg = f"오류: {str(e)[:200]}"
                store.set_apply_status(gi, status, msg)
                label = {"applied": "지원 완료", "unknown": "지원 확인 불가", "duplicate": "이미 지원",
                         "hold": "보류(지원 단계)", "failed": "지원 실패"}[status]
                counts[label] += 1
                row["결과"], row["사유"] = label, msg
                log(f"    -> {label}: {msg}")
            if len(to_apply) > limit:
                notes.append(f"지원 대상 {len(to_apply)}건 중 1회 최대 {limit}건만 지원했습니다.")
    except StopAgent as e:
        stopped = str(e)
        log("!! " + stopped)

    report = {
        "started": started.isoformat(timespec="seconds"),
        "finished": datetime.now().isoformat(timespec="seconds"),
        "mode": "자동 지원" if apply_mode else "테스트",
        "counts": dict(counts),
        "notes": notes + ([f"중단: {stopped}"] if stopped else []),
        "rows": rows,
    }
    path = write_report(report, report_dir)
    print_summary(report, log)
    log(f"리포트: {path}")
    return report


def _stub_ai(detail: dict, why: str) -> Judgement:
    return Judgement(
        company_name=(detail.get("company_candidates") or [""])[0], title=detail.get("title", ""), duties="",
        requirements="", preferred="", experience="", employment_type="", salary="", location="", deadline="",
        apply_method=detail.get("apply_type", ""), needs_extra_documents=False, blocked_company_suspected=True,
        decision="skip", score=0, must_unmet=[], reasons=[why],
    )


def _row(job: dict, rec: dict | None, result: str, reason: str) -> dict:
    rec = rec or {}
    return {
        "기업": rec.get("company") or "",
        "공고": (rec.get("title") or job.get("title") or "")[:60],
        "점수": rec.get("score") if rec.get("score") is not None else "",
        "결과": result,
        "사유": reason,
        "URL": job["url"],
    }


def print_summary(report: dict, log=print):
    c = report["counts"]
    keys = ["검색", "분석", "지원 대상", "지원 완료", "지원 확인 불가", "지원 실패", "보류(지원 단계)", "제외", "보류", "이미 지원", "실패"]
    log("\n===== 실행 결과 (" + report["mode"] + ") =====")
    log("  " + " | ".join(f"{k} {c.get(k, 0)}" for k in keys))
    for n in report["notes"]:
        log("  * " + n)


def write_report(report: dict, report_dir: Path) -> Path:
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = report["started"].replace(":", "").replace("-", "")
    path = report_dir / f"run_{stamp}.md"
    c = report["counts"]
    lines = [
        f"# 실행 리포트 {report['started']}",
        "",
        f"- 모드: **{report['mode']}**",
        f"- 시작/종료: {report['started']} ~ {report['finished']}",
        "",
        "| 항목 | 건수 |",
        "|---|---|",
        *[f"| {k} | {v} |" for k, v in c.items()],
        "",
    ]
    if report["notes"]:
        lines += ["## 알림", *[f"- {n}" for n in report["notes"]], ""]
    lines += ["## 공고별 판단", "", "| 기업 | 공고 | 점수 | 결과 | 사유 | URL |", "|---|---|---|---|---|---|"]
    for r in report["rows"]:
        cells = [str(r[k]).replace("|", "/").replace("\n", " ") for k in ("기업", "공고", "점수", "결과", "사유", "URL")]
        lines.append("| " + " | ".join(cells) + " |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
