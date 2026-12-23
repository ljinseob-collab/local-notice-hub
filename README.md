# 강남·개포 동네 공지·혜택 모음

강남구청 · 강남구 보건소 · 개포1~4동 주민센터 · 서울시의 공식 게시판을 한 곳에서 모아 보는 정적 웹사이트입니다.
공지, 행사·이벤트, 혜택·지원, 육아·보건을 기관·분류 칩과 검색어로 거를 수 있습니다.
**지도에 7개 관공서 핀(기관명 + 소식 건수)이 뜨고, 핀을 누르면 그 관공서의 소식만 필터링**됩니다.

- 라이브 주소: https://notice.mohading.com/ (GitHub Pages, `main` / `docs`, 커스텀 도메인 `docs/CNAME`)
- 이전 주소: https://ljinseob-collab.github.io/local-notice-hub/
- 화면: `docs/index.html` · `docs/style.css` · `docs/app.js`
- 데이터: `docs/data/notices.json` (공식 사이트에서 실제 수집) · `docs/data/agencies.json` (관공서 좌표·주소·링크)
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

## 관공서 지도 연동 (`docs/data/agencies.json`)

지도는 **Leaflet 1.9.4 (CDN)** 으로 그리고, 배경 타일은 **OpenStreetMap**을 먼저 씁니다.
타일 로드에 실패하면 **Esri Light Gray**로 한 번 더 시도하고, 그것도 실패하면 은은한 격자 배경 위에 핀·라벨·거리만 그립니다(하단 안내 문구).

| id | 이름 | 주소 | 위도, 경도 (Kakao Map) | 매칭되는 공지 |
|---|---|---|---|---|
| `gangnam-gu-office` | 강남구청 | 서울특별시 강남구 학동로 426 | 37.51733, 127.04738 | `source = 강남구청` |
| `gangnam-health-center` | 강남구 보건소 | 서울특별시 강남구 선릉로 668 | 37.51632, 127.04231 | `source = 강남구 보건소` |
| `gaepo1-dong` | 개포1동 주민센터 | 서울특별시 강남구 선릉로 35 | 37.48245, 127.06025 | `source = 개포동 주민센터`, `subSource = 개포1동` |
| `gaepo2-dong` | 개포2동 주민센터 | 서울특별시 강남구 개포로 511 | 37.48982, 127.06913 | `subSource = 개포2동` |
| `gaepo3-dong` | 개포3동 주민센터 | 서울특별시 강남구 개포로 607 | 37.49212, 127.07370 | `subSource = 개포3동` |
| `gaepo4-dong` | 개포4동 주민센터 | 서울특별시 강남구 개포로24길 33 | 37.47716, 127.04993 | `subSource = 개포4동` |
| `seoul-city-hall` | 서울특별시청 | 서울특별시 중구 세종대로 110 | 37.56682, 126.97865 | `source = 서울시` |

- 좌표·주소·전화·카카오맵 링크는 `maps places --country KR` (Kakao Map 기본)로 조회한 값입니다.
- 개포1동 주민센터는 공식 주소(선릉로 35)를 지오코딩한 Kakao 좌표를 씁니다. Google Maps가 주는 37.5200, 127.0439는 실제 위치와 달라 제외했습니다.
- 지도 핀: 기관명 라벨 + 현재 분류·검색어 기준 소식 건수 뱃지. 핀(또는 지도 아래 관공서 칩)을 누르면 핀이 강조되고 배너(기관명·주소·거리·전체 보기)와 목록이 그 기관만으로 좁혀집니다.
- `📍 내 위치 찾기`: Geolocation으로 파란 점(정확도 원 포함)을 찍고 각 관공서까지의 거리(`350m`, `1.2km`)를 관공서 칩·배너·핀 마우스 오버에 표시합니다. 권한이 이미 허용된 경우에만 첫 로드 때 자동으로 위치를 확인합니다. 거부/실패 시에는 개포동 일대를 기본으로 보여주고 안내 문구만 띄웁니다.
- 기본 화면: 모바일(폴드8 336px)은 개포·강남 6곳에 맞춘 축척(서울시청은 칩으로 이동), PC(1000px 이상)는 왼쪽 고정 지도 + 오른쪽 목록 2단 레이아웃으로 7곳을 한 화면에 담습니다.
- 기존 기관 칩(전체/강남구청/보건소/개포동/서울시)·분류 칩·검색어·빠른 태그와 함께 동작하며, 1:1인 기관 칩(강남구청·보건소·서울시)은 해당 관공서 선택과 같습니다.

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
