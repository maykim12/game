"""잡코리아 브라우저 자동화 (Playwright, 영구 세션).

페이지 구조 변경에 덜 취약하도록 CSS 클래스명 대신
  - 공고 링크:  /Recruit/GI_Read/{숫자}  URL 패턴
  - 버튼:       화면에 보이는 텍스트(즉시지원, 지원하기 ...)
  - 상세 내용:  모든 frame 의 본문 텍스트 + JSON-LD/메타태그
를 기준으로 동작한다. 사이트 구조가 다르면 `python main.py probe <URL>` 로 화면을 저장해 확인한다.
"""
from __future__ import annotations

import json
import random
import re
import time
from pathlib import Path
from urllib.parse import quote

from playwright.sync_api import Page, TimeoutError as PWTimeout, sync_playwright

GI_RE = re.compile(r"/Recruit/GI_Read/(\d+)", re.I)

# CAPTCHA·추가 인증·접근 제한: 우회하지 않고 즉시 중단
BLOCK_PATTERNS = re.compile(
    r"captcha|자동입력\s*방지|보안\s*문자|로봇이\s*아닙니다|비정상적인\s*(접근|요청)|접근이\s*(차단|제한)|"
    r"본인\s*인증이\s*필요|추가\s*인증",
    re.I,
)
SUCCESS_PATTERNS = re.compile(
    r"지원이\s*완료|지원\s*완료\s*되었|지원되었습니다|입사\s*지원이\s*완료|지원을\s*완료(했|하였)", re.I
)
DUPLICATE_PATTERNS = re.compile(r"이미\s*(입사\s*)?지원|중복\s*지원|지원\s*이력이\s*있", re.I)
EXTRA_REQUIRED_PATTERNS = re.compile(
    r"사전\s*질문|질문에\s*답변|자기소개서를?\s*(작성|첨부|등록)해|추가\s*서류|포트폴리오를?\s*(첨부|제출)해", re.I
)
QUICK_APPLY_TEXT = "즉시지원"
EXTERNAL_APPLY_RE = re.compile(r"홈페이지\s*지원|홈페이지에서\s*지원|이메일\s*지원|우편\s*지원")
SUBMIT_TEXTS = ["지원하기", "입사지원하기", "제출하기", "지원 완료하기", "지원완료"]


class StopAgent(Exception):
    """CAPTCHA/접근 제한 등으로 실행을 즉시 중단해야 할 때."""


class JobKorea:
    def __init__(self, settings: dict, session_dir: Path, headless: bool | None = None, log=print):
        self.s = settings
        self.base = settings["jobkorea"]["base_url"].rstrip("/")
        self.session_dir = session_dir
        b = settings["browser"]
        self.headless = b["headless"] if headless is None else headless
        self.delay = b.get("delay_sec") or [3, 6]
        self.exe = b.get("executable_path") or None
        self.log = log
        self.dialogs: list[str] = []

    # ---------- lifecycle ----------
    def __enter__(self):
        self.session_dir.mkdir(parents=True, exist_ok=True)
        self._pw = sync_playwright().start()
        self.ctx = self._pw.chromium.launch_persistent_context(
            str(self.session_dir),
            headless=self.headless,
            executable_path=self.exe,
            locale="ko-KR",
            viewport={"width": 1280, "height": 900},
        )
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        self._watch_dialogs(self.page)
        self.ctx.on("page", self._watch_dialogs)
        return self

    def __exit__(self, *exc):
        try:
            self.ctx.close()
        finally:
            self._pw.stop()

    def _watch_dialogs(self, page: Page):
        def handle(d):
            self.dialogs.append(d.message)
            self.log(f"    [dialog] {d.message.strip()[:100]}")
            d.accept()

        page.on("dialog", handle)

    # ---------- helpers ----------
    def url(self, path: str) -> str:
        return path if path.startswith("http") else self.base + path

    def pause(self):
        time.sleep(random.uniform(*self.delay))

    def goto(self, url: str, page: Page | None = None):
        page = page or self.page
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        try:
            page.wait_for_load_state("networkidle", timeout=8000)
        except PWTimeout:
            pass
        self.check_blocked(page)
        self.pause()

    def all_text(self, page: Page | None = None) -> str:
        page = page or self.page
        parts = []
        for fr in page.frames:
            try:
                parts.append(fr.inner_text("body", timeout=3000))
            except Exception:
                continue
        return "\n".join(p for p in parts if p)

    def check_blocked(self, page: Page | None = None):
        page = page or self.page
        text = self.all_text(page)[:20000]
        m = BLOCK_PATTERNS.search(text)
        if m or page.locator("iframe[src*='captcha'], iframe[src*='recaptcha']").count():
            raise StopAgent(f"CAPTCHA/추가 인증/접근 제한 감지 ('{m.group(0) if m else 'captcha iframe'}') - 우회하지 않고 중단합니다.")

    def _visible(self, locator):
        return [locator.nth(i) for i in range(locator.count()) if locator.nth(i).is_visible()]

    # ---------- login ----------
    def is_logged_in(self) -> bool:
        self.goto(self.base + "/")
        return "로그아웃" in self.all_text()

    def interactive_login(self):
        self.page.goto(self.base + "/")
        print("\n열린 브라우저에서 잡코리아 [로그인]을 눌러 직접 로그인해 주세요. (CAPTCHA/인증도 직접 처리)")
        input("로그인이 끝나면 이 터미널에서 Enter 를 누르세요... ")
        ok = self.is_logged_in()
        print("로그인 확인됨. 세션이 .session/ 에 저장되었습니다." if ok else "로그인 상태를 확인하지 못했습니다. 다시 시도해 주세요.")
        return ok

    # ---------- search ----------
    def search(self, keyword: str, max_pages: int) -> list[dict]:
        found: dict[str, dict] = {}
        tmpl = self.s["jobkorea"]["search_path"]
        for page_no in range(1, max_pages + 1):
            self.goto(self.url(tmpl.format(kw=quote(keyword), page=page_no)))
            links = self.page.eval_on_selector_all(
                "a[href*='GI_Read']",
                "els => els.map(e => ({href: e.href, text: (e.innerText||'').trim()}))",
            )
            before = len(found)
            for l in links:
                m = GI_RE.search(l["href"])
                if not m:
                    continue
                gi = m.group(1)
                item = found.setdefault(gi, {"gi_no": gi, "url": self.url(self.s["jobkorea"]["detail_path"].format(gi_no=gi)), "title": "", "keyword": keyword})
                if len(l["text"]) > len(item["title"]):
                    item["title"] = l["text"].split("\n")[0][:120]
            self.log(f"  검색 '{keyword}' p{page_no}: 공고 {len(found) - before}건")
            if len(found) == before:
                break
        return list(found.values())

    # ---------- applied list ----------
    def applied_ids(self) -> set[str]:
        path = self.s["jobkorea"].get("applied_list_path")
        if not path:
            raise RuntimeError("settings.yaml 의 jobkorea.applied_list_path(잡코리아 지원현황 페이지 주소)가 비어 있습니다.")
        self.goto(self.url(path))
        text = self.all_text()
        if "로그아웃" not in text:
            raise RuntimeError("지원현황 페이지에서 로그인 상태를 확인하지 못했습니다.")
        html = "\n".join(fr.content() for fr in self.page.frames if not fr.is_detached())
        return set(GI_RE.findall(html))

    # ---------- detail ----------
    def fetch_detail(self, job: dict) -> dict:
        self.goto(job["url"])
        p = self.page
        text = self.all_text()
        candidates = []
        # JSON-LD (schema.org JobPosting)
        for raw in p.eval_on_selector_all("script[type='application/ld+json']", "els => els.map(e => e.textContent)"):
            try:
                data = json.loads(raw)
            except Exception:
                continue
            for d in data if isinstance(data, list) else [data]:
                org = d.get("hiringOrganization") if isinstance(d, dict) else None
                if isinstance(org, dict) and org.get("name"):
                    candidates.append(org["name"])
        # 메타태그 / 타이틀: "[회사명] 공고명" 또는 "회사명 채용 - ..." 형태
        for sel in ["meta[property='og:title']", "meta[name='title']"]:
            el = p.query_selector(sel)
            if el and el.get_attribute("content"):
                candidates += _company_from_title(el.get_attribute("content"))
        candidates += _company_from_title(p.title())
        # 명시적 data 속성(테스트/향후 구조 대응)
        for el in p.query_selector_all("[data-company-name]"):
            candidates.append(el.get_attribute("data-company-name"))
        candidates = list(dict.fromkeys(c.strip() for c in candidates if c and c.strip()))

        quick = self._visible(p.locator(f"button:has-text('{QUICK_APPLY_TEXT}'), a:has-text('{QUICK_APPLY_TEXT}')"))
        if quick:
            apply_type = "quick"
        elif EXTERNAL_APPLY_RE.search(text):
            apply_type = "external"
        else:
            apply_type = "unknown"
        already = bool(DUPLICATE_PATTERNS.search(text)) or bool(
            self._visible(p.locator("button:has-text('지원완료'), a:has-text('지원완료')"))
        )
        return {
            **job,
            "title": job.get("title") or p.title(),
            "company_candidates": candidates,
            "apply_type": apply_type,
            "already_applied_on_site": already,
            "text": text,
        }

    # ---------- apply ----------
    def apply(self, url: str, resume_title: str, before_submit=None) -> tuple[str, str]:
        """반환 status:
        applied   - 지원 완료 화면/메시지 확인
        unknown   - 제출 버튼은 눌렀으나 완료 확인 실패 (자동 재시도 금지)
        duplicate - 이미 지원한 공고
        hold      - 제출 전 중단 (외부지원/추가서류/이력서 선택 불가 등)
        """
        self.dialogs.clear()
        self.goto(url)
        p = self.page
        quick = self._visible(p.locator(f"button:has-text('{QUICK_APPLY_TEXT}'), a:has-text('{QUICK_APPLY_TEXT}')"))
        if not quick:
            return "hold", "즉시지원 버튼 없음"
        try:
            with self.ctx.expect_page(timeout=4000) as new_page:
                quick[0].click()
            target = new_page.value
            target.wait_for_load_state("domcontentloaded")
        except PWTimeout:
            target = p
        time.sleep(2)
        self.check_blocked(target)

        text = self.all_text(target) + "\n".join(self.dialogs)
        if DUPLICATE_PATTERNS.search(text):
            return "duplicate", "이미 지원한 공고 (사이트 안내)"
        if EXTRA_REQUIRED_PATTERNS.search(text) or self._visible(target.locator("textarea")):
            return "hold", "추가 질문/서류 입력이 필요한 지원 양식"
        if target.locator("input[type=file][required]").count():
            return "hold", "필수 첨부파일 요구"

        # 이력서 선택
        if not resume_title:
            return "hold", "사용할 이력서 제목(apply.resume_title) 미설정"
        resume = self._visible(target.get_by_text(resume_title, exact=False))
        if not resume:
            return "hold", f"지정 이력서 '{resume_title}' 를 지원 화면에서 찾지 못함"
        resume[-1].click()
        time.sleep(0.5)

        submit = []
        for t in SUBMIT_TEXTS:
            submit = self._visible(target.locator(f"button:has-text('{t}'), a:has-text('{t}'), input[value='{t}']"))
            submit = [b for b in submit if QUICK_APPLY_TEXT not in (b.inner_text() or "")]
            if submit:
                break
        if not submit:
            return "hold", "최종 지원(제출) 버튼을 찾지 못함"

        if before_submit:
            before_submit()  # DB에 attempted 기록 (크래시 시 재지원 방지)
        submit[-1].click()

        # 완료 확인 (최대 15초)
        deadline = time.time() + 15
        while time.time() < deadline:
            time.sleep(1)
            pages = [target] + [pg for pg in self.ctx.pages if pg not in (target,)]
            blob = "\n".join(self.dialogs)
            for pg in pages:
                try:
                    blob += "\n" + self.all_text(pg)
                except Exception:
                    pass
            if SUCCESS_PATTERNS.search(blob):
                return "applied", "지원 완료 메시지 확인"
            if BLOCK_PATTERNS.search(blob):
                raise StopAgent("지원 중 CAPTCHA/추가 인증 감지 - 중단합니다.")
        return "unknown", "제출 후 완료 화면을 확인하지 못함 (재시도하지 않음, 잡코리아에서 직접 확인 필요)"

    # ---------- probe ----------
    def probe(self, url: str, out_dir: Path, open_apply: bool = False):
        out_dir.mkdir(parents=True, exist_ok=True)
        self.goto(url)
        self._dump(self.page, out_dir / "detail")
        if open_apply:
            quick = self._visible(self.page.locator(f"button:has-text('{QUICK_APPLY_TEXT}'), a:has-text('{QUICK_APPLY_TEXT}')"))
            if not quick:
                print("즉시지원 버튼이 없습니다.")
                return
            try:
                with self.ctx.expect_page(timeout=4000) as np_:
                    quick[0].click()
                target = np_.value
            except PWTimeout:
                target = self.page
            time.sleep(3)
            self._dump(target, out_dir / "apply_form")
            print("지원 화면을 저장했습니다. (제출 버튼은 누르지 않았습니다)")

    def _dump(self, page: Page, prefix: Path):
        page.screenshot(path=f"{prefix}.png", full_page=True)
        Path(f"{prefix}.html").write_text(page.content(), encoding="utf-8")
        Path(f"{prefix}.txt").write_text(self.all_text(page), encoding="utf-8")
        buttons = page.eval_on_selector_all(
            "button, a, input[type=submit], input[type=button]",
            "els => els.filter(e => e.offsetParent !== null).map(e => (e.innerText || e.value || '').trim()).filter(t => t && t.length < 30)",
        )
        Path(f"{prefix}_buttons.txt").write_text("\n".join(dict.fromkeys(buttons)), encoding="utf-8")
        print(f"  저장: {prefix}.png / .html / .txt / _buttons.txt")


def _company_from_title(title: str | None) -> list[str]:
    if not title:
        return []
    out = []
    m = re.match(r"\s*\[([^\]]+)\]", title)
    if m:
        out.append(m.group(1))
    m = re.match(r"\s*([^\[\]\-|]+?)\s*(?:채용|공채|채용공고)\b", title)
    if m:
        out.append(m.group(1))
    return out
