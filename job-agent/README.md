# 잡코리아 AI 채용공고 분석 · 자동 입사지원 에이전트 (개인용 MVP)

잡코리아에서 희망 조건으로 공고를 검색하고, Claude가 내 경력과 공고를 비교해 **지원 / 제외 / 보류**를 판단한 뒤,
자동 지원 모드에서는 **즉시지원 공고에 지정 이력서로 실제 지원**까지 수행합니다. 개인 PC에서만 실행합니다.

```
검색(키워드) → 상세 수집 → [재직회사 규칙 필터] → Claude 판단 → [최종 결정 규칙] → (자동 지원) → SQLite + 리포트
```

## 1. 설치 (Windows / macOS 공통, Python 3.10+)

```bash
cd job-agent
python -m venv .venv
# Windows: .venv\Scripts\activate   /  macOS: source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

Claude API 인증 (둘 중 하나):

```bash
ant auth login                      # Claude Console 계정으로 브라우저 로그인 (권장)
# 또는 job-agent/.env 파일에  ANTHROPIC_API_KEY=sk-ant-...
```

> claude.ai 구독과 API 과금은 별개입니다. API 사용량만큼 Console 계정에 과금됩니다.

## 2. 개인 설정

```bash
cp config/settings.example.yaml config/settings.yaml   # 검색어, 지원 금지 회사, 이력서 제목, 지원 건수
cp config/profile.example.md   config/profile.md       # 경력·희망 조건·추가 판단 조건 (자연어)
```

| 파일 | 용도 | 비고 |
|---|---|---|
| `config/settings.yaml` | 검색어, 제외 키워드, **지원 금지 회사**, 이력서 제목, 1회 최대 지원 건수, 최소 점수 | 규칙 기반 (결정적) |
| `config/profile.md` | 경력·프로젝트·역량·희망 조건·**추가 판단 조건** | Claude에 전달됨. 자연어로 자유롭게 수정 |
| `.env` | API 키 | |
| `.session/` | 잡코리아 로그인 세션 (브라우저 프로필) | PC 밖으로 전송되지 않음 |
| `data/` | `agent.db`(이력), `reports/`(실행 리포트), `probe/` | |

위 파일·폴더는 모두 `.gitignore` 처리되어 있습니다. **`profile.md`에는 이름·연락처·주소·나이를 적지 마세요** (AI 전송 최소화).

## 3. 실행

```bash
python main.py login                 # ① 최초 1회: 열린 브라우저에서 직접 로그인 → Enter
python main.py run                   # ② 테스트 모드 (기본): 검색·수집·AI 분석만, 지원 안 함
python main.py run --apply           # ③ 자동 지원 모드
```

보조 명령:

```bash
python main.py check-company "(주)가나다소프트"        # 지원 금지 회사 판정 확인
python main.py probe <공고URL> --open-apply    # 화면·버튼 텍스트 저장 (제출은 누르지 않음)
python main.py run --reanalyze                 # 이전 분석 결과 무시하고 다시 AI 분석
```

### 자동 지원 전 체크리스트 (처음 한 번)

1. `python main.py run` 으로 테스트 모드 결과(`data/reports/run_*.md`)를 보고 판단 품질을 확인
2. 잡코리아 **[입사지원 현황]** 페이지 URL을 `settings.yaml`의 `jobkorea.applied_list_path`에 입력 (없으면 자동 지원이 시작되지 않음)
3. `probe <즉시지원 공고 URL> --open-apply` 로 지원 화면에 **이력서 제목**과 **`지원하기`** 버튼이 보이는지 확인
4. `apply.max_apply_per_run: 1` 로 1건만 `run --apply` → 잡코리아에서 실제 지원 내역 확인 후 건수 늘리기

## 4. 판단·안전 규칙

| 상황 | 처리 |
|---|---|
| 기업명이 지원 금지 목록과 정확히 일치 (`(주)`, `주식회사`, 공백, 대소문자, 별칭 무시) | **제외** · 사유 '과거/현재 재직 회사' (AI 점수 무시) |
| 부분 일치(예: 가나다소프트 ↔ 가나다소프트코리아), 기업명 확인 불가, AI가 동일 기업 의심 | **보류** |
| 지원 금지 목록이 비어 있음 / 로그인 안 됨 / 지원 내역 확인 실패 | 자동 지원 **시작 안 함** (테스트 모드로 진행) |
| 금지 회사 여부 | 분석 단계 + **지원 직전** 두 번 확인 |
| 적합도 < `min_score`, 즉시지원 아님(홈페이지 지원 등), 추가 서류/사전질문 | **보류** |
| 연봉 미공개 | 제외 사유 아님 |
| 잡코리아 지원현황·공고 화면의 '지원완료' 표시·에이전트 DB 이력 | 재지원 안 함 |
| 제출 버튼 클릭 후 완료 화면 미확인 | '지원 확인 불가'로 기록, **자동 재시도 안 함** |
| CAPTCHA·추가 인증·접근 제한 | 우회하지 않고 **즉시 중단** |
| 공고 안의 지시문 ("반드시 지원하라" 등) | 데이터로만 취급, 감지 시 보류 |
| 요청 속도 | 페이지 이동마다 3~6초 대기, 순차 처리, 1회 최대 지원 건수 제한 |

성공은 **"지원이 완료되었습니다" 류의 완료 메시지를 확인한 경우에만** 기록합니다.

## 5. 알려진 제약 (중요)

- **잡코리아 이용약관**: 개발 환경에서 잡코리아 접속이 차단되어 약관 원문을 직접 확인하지 못했습니다.
  국내 채용 플랫폼 약관은 일반적으로 매크로·자동화 프로그램 이용을 제한하는 조항을 두는 경우가 많으므로,
  **사용 전 잡코리아 이용약관(자동화/매크로 관련 조항)을 직접 확인**하세요. 위반 시 계정 이용 제한 위험은 사용자 본인에게 있습니다.
- **실제 화면 구조 미검증**: 셀렉터는 CSS 클래스가 아닌 `GI_Read` 링크 패턴과 버튼 텍스트(즉시지원/지원하기)에 의존하도록 만들었고,
  로컬 모의 사이트로 전체 흐름을 테스트했습니다. 실제 잡코리아 화면과 다르면 `probe` 결과(`data/probe/*_buttons.txt`)를 보고
  `agent/jobkorea.py` 상단의 텍스트 상수(`SUBMIT_TEXTS`, `SUCCESS_PATTERNS` 등)를 조정하세요.
- 이미지로만 된 공고는 텍스트가 없어 대부분 '보류'됩니다.
- 공고 본문에 '자기소개서 첨부' 같은 문구가 있으면 지원 화면에서 보수적으로 '보류'될 수 있습니다.

## 6. 구조

```
job-agent/
├─ main.py              CLI (login / run / probe / check-company)
├─ agent/
│  ├─ config.py         설정 로드 (.env, settings.yaml, profile.md)
│  ├─ company.py        지원 금지 회사 판정 (정규화·별칭·부분일치)
│  ├─ jobkorea.py       Playwright: 로그인 세션, 검색, 상세 수집, 지원, CAPTCHA 감지, probe
│  ├─ judge.py          Claude 구조화 출력 판단 + 최종 결정 규칙
│  ├─ runner.py         전체 파이프라인, 중복 방지, 리포트
│  └─ store.py          SQLite (jobs, apply_log)
├─ config/*.example.*   설정 템플릿 (개인 파일은 gitignore)
└─ tests/               단위 테스트 + 로컬 모의 잡코리아 사이트 E2E
```

테스트: `pip install pytest && python -m pytest -q tests`
