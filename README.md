# 강남·개포 동네 공지·혜택 모음 (프로토타입)

강남구청 · 강남구 보건소 · 개포1~4동 주민센터 · 서울시의 공식 게시판을 한 곳에서 모아 보는 정적 웹사이트 프로토타입입니다.
공지, 행사·이벤트, 혜택·지원, 육아·보건을 기관·분류 칩과 검색어로 거를 수 있습니다.

- 라이브 주소: https://ljinseob-collab.github.io/local-notice-hub/ (GitHub Pages, `main` / `docs`)
- 화면: `docs/index.html` · `docs/style.css` · `docs/app.js`
- 데이터: `docs/data/notices.json` (공식 사이트에서 실제 수집)
- 수집 스크립트: `scripts/collect.py`

## 수집 출처 (실제 공식 페이지)

| 출처(`source`) | 게시판 | 수집 방법 |
|---|---|---|
| 강남구청 | 공지사항 (`B_000001`), 행사 (`B_000045`) | 공식 RSS(`/portal/rss/rssList.do`) + 게시판 목록(30건/쪽) |
| 강남구 보건소 | 공지사항 (`health.gangnam.go.kr/web/community/notice.do`) | 게시판 목록 2쪽(20건) + 상세 본문 요약 |
| 개포동 주민센터 | 개포1~4동 새소식 (`/center/board/B_000282/list.do`) | 동별 게시판 목록 2쪽(20건 × 4동) |
| 서울시 | 분야별새소식 (`/realmnews/ex/exlist.do`) | 목록 4쪽(40건), 목록에 있는 AI 요약 사용 |

- 모든 데이터는 수집 시점의 공개 게시판에서 가져온 실제 글이며, 더미 데이터는 없습니다.
- 최근 **180일** 안에 게시된 글만 싣습니다(오래된 행사 제외).
- 같은 글이 강남구청 공지사항과 강남구 보건소 공지에 함께 올라오는 경우가 있어(같은 CMS 글번호), 제목이 같으면 **강남구 보건소 1건**만 남깁니다.
- 개포동 주민센터 새소식은 게시판 목록에 본문이 없어 제목만 표시합니다(`summary` 빈 문자열).
- `category`는 제목·요약 키워드 점수 기반 자동 태깅입니다(공지 / 행사·이벤트 / 혜택·지원 / 육아·보건).

## `docs/data/notices.json` 구조

```json
{
  "generatedAt": "2026-12-21T12:29:58+09:00",
  "total": 172,
  "sources": ["강남구청", "강남구 보건소", "개포동 주민센터", "서울시"],
  "categories": ["공지", "행사·이벤트", "혜택·지원", "육아·보건"],
  "counts": { "강남구청": 32, "강남구 보건소": 20, "개포동 주민센터": 80, "서울시": 40 },
  "latest": { "강남구청": "2026-12-21", "...": "..." },
  "categoryCounts": { "공지": 67, "행사·이벤트": 39, "혜택·지원": 46, "육아·보건": 20 },
  "windowDays": 180,
  "dataGoKrKeyConfigured": false,
  "notices": [
    {
      "id": "gnn-1076766",
      "title": "…",
      "source": "강남구청",
      "subSource": "공지사항",
      "category": "육아·보건",
      "publishedAt": "2026-12-21",
      "url": "https://www.gangnam.go.kr/board/B_000001/1076766/view.do?mid=ID05_040101",
      "summary": "…"
    }
  ]
}
```

## 로컬에서 실행

```bash
pip install -r requirements.txt
python3 scripts/collect.py            # 공식 사이트에서 새로 수집 → docs/data/notices.json
python3 -m http.server 8000 --directory docs
# 브라우저에서 http://localhost:8000/ 열기
```

`python3 scripts/collect.py --skip-detail`로 실행하면 상세 본문 요약(강남구청·보건소 상세 페이지 요청)을
건너뛰어 빠르게 동작을 확인할 수 있습니다.

## 보조금24/복지 API 연동 지점 (`DATA_GO_KR_KEY`)

공공데이터포털 인증키가 필요한 보조금24/복지 API는 키 없이 호출할 수 없어 이번 프로토타입에서는
수집하지 않았습니다. 대신 `scripts/collect.py`의 `collect_datagokr_benefits()`에 연동 지점을 남겨 두었고,
환경변수 `DATA_GO_KR_KEY`가 설정되면 같은 스키마(`source`를 추가한 항목)로 반환하도록 확장하면 됩니다.
현재 데이터에는 보조금24·복지로 등 공식 혜택 페이지 바로가기를 화면 하단에 링크해 두었습니다.

## 자동 갱신 (GitHub Actions)

`.github/workflows/update.yml`을 두면 매일 오전 7시 17분(KST)에 `scripts/collect.py`를 실행해
`docs/data/notices.json`을 갱신·커밋할 수 있습니다. 다만 GitHub App 연결 토큰에 `workflows` 권한이 없으면
워크플로 파일이 포함된 푸시가 거부되므로, 이 저장소에는 **활성 워크플로 대신 템플릿**(`workflow/update.yml`)만
두었습니다. 저장소 Settings → Actions에서 워크플로를 허용한 뒤 템플릿을 `.github/workflows/update.yml`로
복사해 올리면 자동 갱신이 켜집니다.

## 배포

- GitHub Pages: `main` 브랜치의 `docs/` 폴더를 소스로 배포
- 빌드 과정 없는 정적 파일(HTML/CSS/JS/JSON)
