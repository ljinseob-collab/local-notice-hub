# 우리 동네 지원금·혜택·행사 (서울 25개 구 · 기본 화면: 강남구)

**서울시 25개 자치구**의 구청 · 보건소 · 육아종합지원센터와 서울시 · 탄생육아 몽땅정보통의 공식 게시판, **보조금24 Open API**(서울 25개 자치구·서울시 본청·중앙부처 혜택)를 한 곳에서 모아 보는 정적 웹사이트입니다. 기본 화면은 **강남구**이며(강남구청 · 보건소 · 개포1~4동 주민센터 · 가족센터 · 개포도서관 세부 핀 유지), 상단 **지역 선택**에서 다른 자치구나 서울 전체를 고를 수 있습니다(`?district=songpa` URL 쿼리 지원).

- **제목·`canonical` 동적 갱신**: 루트 `/`와 `서울 전체`(`?district=all`)는 **`우리 동네 지원금·혜택·행사`**, `?district={slug}`로 직접 열거나 콤보박스에서 특정 구를 고르면 **`{구이름} 지원금·혜택·행사`**(예: `송파구 지원금·혜택·행사`)이 `<h1>`·`document.title`·`og:title`에 적용됩니다. `<link rel="canonical">`·`og:url`도 루트는 `https://notice.mohading.com/`, 특정 구는 `https://notice.mohading.com/?district={slug}`로 함께 바뀝니다.
공지, 행사·이벤트, 혜택·지원, 육아·보건을 기관·분류 칩과 검색어로 거를 수 있습니다.
카드에는 원문·게시판 메타데이터에서 확인되는 **담당 관공서(부서) · 신청처/방법 · 대상 · 기간**을 표시하고(없는 항목은 숨김), **📍 지도에서 보기**로 해당 관공서 핀으로 이동합니다.
구를 고르면 그 구의 JSON만 불러와 지도 `flyTo`·기관 핀·카드 목록을 바꾸고, 서울시청·몽땅정보통·보조금24의 서울시/전국 혜택은 **서울시·전국 공통 포함** 토글로 함께 보거나 끌 수 있습니다.

- 라이브 주소: https://notice.mohading.com/ (GitHub Pages, `main` / `docs`, 커스텀 도메인 `docs/CNAME`)
- 이전 주소: https://ljinseob-collab.github.io/local-notice-hub/
- 화면: `docs/index.html` · `docs/style.css` · `docs/app.js`
- 데이터: `docs/data/districts-index.json`(25개 구 메타) · `docs/data/common.json`(서울시·몽땅정보통·보조금24 공통) · `docs/data/districts/{slug}.json`(자치구별 25개) · `docs/data/agencies.json`(전체 84개 기관)
- 수집 스크립트: `scripts/collect.py` · 검증 스크립트: `scripts/verify_seoul25.py` · 기관 좌표 원본: `scripts/seoul_agencies.json`

## 서울 25개 자치구 확장 구조 (2026-12-23)

- **데이터 분리 로딩**: 첫 화면은 `districts-index.json` + `common.json`(237건: 서울시 40 · 탄생육아 몽땅정보통 53 · 보조금24 서울시 45/전국 99) + 선택한 자치구 JSON 하나만 fetch·캐시합니다. `서울 전체`를 고르면 25개 구 JSON을 합쳐 보여줍니다(페이지당 30건).
- **보조금24 Open API**: 전국 10,857건을 1회 조회해 `소관기관명`이 `서울특별시 <구>(보건소)`인 항목을 25개 자치구에 100% 매핑합니다(2026-12-23 기준 840건). 보건소 항목은 `{slug}-health-center`, 그 밖은 `{slug}-gu-office` 핀에 연결합니다.
- **탄생육아 몽땅정보통 `bbs_no=13`**(육아종합지원센터 문화행사 통합 게시판): 강남구만 거르던 것을 25개 자치구 전체로 확장해 각 구의 육아종합지원센터 핀·자치구 JSON에 연결합니다(최근 180일 57건 중 강남 14건).
- **강남구 기존 정밀 수집 보존**: 강남구청 33 · 강남구 보건소 20 · 개포1~4동 80 · 강남구육아종합지원센터 14 · 강남구 가족센터 66 · 개포도서관 10 · 보조금24(강남구) 18 = 241건이 그대로 `districts/gangnam.json`에 있습니다.
- **기관 좌표**: 서울시청 + 25개 구청·보건소·육아종합지원센터 좌표/주소를 `maps` CLI(Kakao Map·Google Maps)로 조회해 검증했습니다(강북구청은 임시청사 창강빌딩, 강동구육아종합지원센터는 강동어린이회관 등 공식 안내 반영).
- 기존 `docs/data/notices.json` 단일 파일은 더 이상 만들지 않습니다. 수집 시 이전 `common.json`·`districts/*.json`·`notices.json`을 기준선으로 읽어 같은 글의 상세 필드를 이어 씁니다.

## 2026-12-29 확장 — 도서관 23곳 · 동 주민센터 API · 양천 백업 · 강북 부분 성공

- **도서관 23곳(15개 구)**: 개포도서관과 같은 CMS라 host + `manage_idx`만 바꿔 같은 파서로 읽습니다(`scripts/seoul_libraries.json`). 기관 핀은 기존 개포도서관만 유지하고, 새로 붙은 도서관·평생학습관은 **소식 목록과 출처 칩(도서관 이름 그대로)** 으로만 노출합니다(좌표를 추정해 핀을 만들지 않음). 고덕평생학습관처럼 최신 글이 180일 밖인 곳은 정상 0건으로 처리합니다.
- **동 주민센터**: 성동 17개 동·양천 18개 동·관악 동 통합 API를 켰습니다. 출처는 `성동구 주민센터`·`양천구 주민센터`·`관악구 주민센터`로 묶고, 카드 아래에 동 이름을 붙입니다. 지도 핀은 만들지 않습니다(동 좌표 추정 금지). 주민 생활과 무관한 행정 공고만 `excludePatterns`로 제외합니다:
  `통장 모집·선출·위촉`, `주민등록 최고/직권/신고의무/사실조사/거주불명/신규발급`, `거주불명`, `최고 공고`, `공시송달`, `직권조치`, `관리주소 이전`, `합격자·서류전형·면접`, `주민등록증 발급통지`, `자치회 사무국(채용)`. 축제·프로그램·모집·김장쓰레기·주차·쉼터 안내·취학아동명부 열람 같은 소식은 남깁니다.
- **양천구 백업**: `YcNotice`(구청)·`YcPbhlthNews`(보건소)는 게시판 HTML 수집이 성공하면 같은 상세 URL로 중복 제거되어 사라지고, HTML이 타임아웃되면 그 글들이 그대로 게시됩니다(최신 글이 웹보다 약 7~8일 늦음). `YcPbhlthHealth`(건강교실·출산교실 강좌)는 별도 강좌 목록으로 `행사·강좌` 소스에 붙고, 강좌 기간(`LECTURE_DT`~`LECTURE_END_DT`)을 카드 기간으로 씁니다.
- **강북구 보건소 부분 성공**: 목록 2페이지 이상만 실패하면 이미 받은 1페이지(최신 10건)를 그대로 싣습니다. 1페이지부터 실패할 때만 게시판 전체 실패로 보고 직전 데이터로 폴백합니다.
- **도서관 단위 폴백**: 도서관·평생학습관은 한 곳이 실패해도 그 곳만 `library:{host}` 단위로 직전 데이터를 유지하고 나머지는 계속 수집합니다.

## 수집 출처 (실제 공식 페이지)

| 출처(`source`) | 게시판 | 수집 방법 |
|---|---|---|
| 강남구청 | 공지사항 (`B_000001`), 행사 (`B_000045`) | 공식 RSS(`/portal/rss/rssList.do`) + 게시판 목록(30건/쪽) |
| 강남구 보건소 | 공지사항 (`health.gangnam.go.kr/web/community/notice.do`) | 게시판 목록 2쪽(20건) + 상세 본문 요약 |
| 개포동 주민센터 | 개포1~4동 새소식 (`/center/board/B_000282/list.do`) | 동별 게시판 목록 2쪽(20건 × 4동) |
| 서울시 | 분야별새소식 (`/realmnews/ex/exlist.do`) | 목록 4쪽(40건), 목록에 있는 AI 요약 사용 + 상세 페이지 담당부서·신청 정보 |
| 강남구 가족센터 | 공지사항 (`gngfamily_notice`), 프로그램 안내 (`gngfamily_program`) — `gangnam.go.kr/office/gngfamily` | 게시판별 3쪽 + 상세 본문 요약·작성팀·신청 정보 |
| 개포도서관 | 공지사항 (`gplib.sen.go.kr/gplib/board/index.do?manage_idx=145&menu_idx=25`) | 목록 1쪽(13건 중 최근 180일) + 상세 본문 요약·작성부서·신청 정보 |
| 서울시교육청 도서관·평생학습관 23곳 | 개포도서관과 같은 CMS — `https://{host}.sen.go.kr/{host}/board/index.do?menu_idx={menu}&manage_idx={N}` (`scripts/seoul_libraries.json`) | 도서관마다 목록 1쪽에서 최근 180일 10건까지 + 상세 본문 요약. 15개 구에 도서관 1종이 붙고, 강남·강동·강서·구로·용산·종로·마포는 2곳 이상 |
| 성동구 주민센터 | 서울 열린데이터광장 `SeongdongNewsList01`~`17` (동별 소식) | 17개 동 전체. 지도 핀 없이 소식 목록에만 노출하고, 통장 모집·주민등록 최고공고·공시송달 같은 행정 공고는 `excludePatterns`로 제외 |
| 양천구·관악구 주민센터 | `YcDongNews`(양천 18개 동 통합) · `GwanakDongNewsList`(관악 동 통합) | 제목·작성일 필드를 실제 필드(`BBS_TITLE`/`BBS_REG_DT`, `TITLE`/`WRITEDAY`)로 연결. 양천은 `BBS_DEPT_NM`에서 동 이름만 뽑아 쓰고 담당자 이름은 싣지 않는다 |
| 강남구육아종합지원센터 | 탄생육아 몽땅정보통의 **육아종합지원센터 문화행사** 통합 게시판(`bbs_no=13`) 중 강남구 글 | 게시판 전체(강남구 최근 180일 14건) + 상세 본문·신청 링크. 센터 자체 사이트 `gncare.go.kr`은 해외 IP 자동 요청을 연결 리셋으로 차단해 이 공식 통합 게시판에서 수집 |
| 탄생육아 몽땅정보통 (옛 몽땅정보 만능키) | 공지사항(`bbs_no=1`, 최근 180일) + 지원사업신청 (`bzmgComtList.do`, 23개 사업) | 게시판 AJAX 목록 + 상세 페이지. 지원사업은 `신청기간/신청방법/이용대상/신청기한` 구조화 필드를 그대로 사용하고 날짜가 없어 `hideDate: true`(정렬 뒤로)·수집일자로 기록 |
| 보조금24 | 행정안전부 보조금24 Open API `api.odcloud.kr/api/gov24/v3/serviceList` (전국 약 1만 8백 건, 인증키 `DATA_GO_KR_KEY`) | 전체 페이지(1,000건/쪽)를 받아 **강남구(18)·서울특별시 본청(45)·중앙부처(99) 핵심 생활 혜택 162건**만 선별. 카드 필드는 API 원문 필드를 그대로 매핑하고 `hideDate: true`로 상시 혜택 정렬 뒤에 둠 |
| 서울 열린데이터광장 Open API (보완) | `openapi.seoul.go.kr:8088/{KEY}/json/{SERVICE}/1/30/` (인증키 `SEOUL_DATA_KEY`) · `scripts/seoul_openapi.json`에 전수 조사·등록한 100개 서비스 중 `collect=true` 30개 | 해외 IP 차단이나 게시판에 없는 기관을 보완 — **은평구청·은평구 보건소·영등포구청·영등포구 보건소**(차단 구) + **용산·양천·관악 육아종합지원센터 공지** + 노원구 보건소 + **성동 17개 동·양천 동·관악 동**(2026-12-29 활성화) + **양천구청·양천구 보건소·양천 보건소 강좌**(게시판 타임아웃 대비 백업). 180일 필터·기존 수집분과 URL/제목 중복 제거 후 자치구 JSON에 병합 |

- 보조금24 선별 기준(결정적 키워드 규칙, `scripts/collect.py`의 `GOV24_*` 상수):
  - `소관기관명`에 **강남구** → `agencyId: gangnam-gu-office` (보건소면 `gangnam-health-center`) → 지도 강남구청 핀에 연결
  - `소관기관명`이 정확히 **서울특별시**(본청) → `agencyId: seoul-city-hall` → 지도 서울시청 핀에 연결. 보훈·참전·위안부·민주화·소상공인·농산물 인증 등 일반 가구와 먼 항목은 제외
  - `소관기관유형`이 **중앙행정기관**이고 기관이 보건복지부·성평등가족부(여성가족부)·교육부·고용노동부·국토교통부·국세청·질병관리청·과기정통부·기후에너지환경부이면서, 제목에 임신·출산·육아·가족·청년·주거·의료·생활지원 키워드가 있는 항목만 → `agencyId: gov24-portal` (온라인, 핀 없음). 기관 운영·시설 지원, 장애인·노인·다문화 등 특정 대상 전용은 제외
  - 같은 날짜(`hideDate`) 안에서 **강남구 → 서울시 → 전국** 순, 각 단계는 API `조회수` 높은 순(`rank` 필드로 정렬)
  - `source: "보조금24"`, `subSource: "<강남구|서울시|전국> · <서비스분야>"`, 분류는 제목에 영유아·출산·보육 키워드가 있으면 `육아·보건`, 나머지는 `혜택·지원`
- `DATA_GO_KR_KEY`는 환경변수로만 읽고 코드·JSON·로그 어디에도 남기지 않습니다. 키가 없으면 보조금24 단계만 건너뜁니다(`dataGoKrKeyConfigured: false`).

- 강남구 가족센터·개포도서관·서울시 상세 페이지에서 `○ 신청기간 : …`, `○ 신청방법 : …`, `○ 지원대상 : …`처럼 **원문에 라벨과 함께 명시된 항목만** 정규식으로 뽑습니다. 추측·날조 없음(없으면 빈 값 → 카드에서 숨김).
- 서울시 공지 `id`는 목록 머리말 `[33226]`이 아니라 상세 URL의 archive 번호(`seoul-535832`)로 고정했습니다.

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
| `gangnam-childcare-center` | 강남구육아종합지원센터 | 서울특별시 강남구 삼성로72길 7 | 37.50263, 127.05975 | `source = 강남구육아종합지원센터` |
| `gangnam-family-center` | 강남구 가족센터 | 서울특별시 강남구 개포로 617-8 | 37.49404, 127.07775 | `source = 강남구 가족센터` |
| `gaepo-library` | 개포도서관 | 서울특별시 강남구 선릉로4길 30 | 37.48310, 127.06390 | `source = 개포도서관` (개축 공사로 휴관 ~2028.6, 임시운영: 서초구 남부순환로 347길 69) |
| `umppa-portal` | 탄생육아 몽땅정보통 | 온라인 포털 (`online: true`, 지도 핀 없음) | — | `source = 탄생육아 몽땅정보통` |
| `gov24-portal` | 보조금24 (전국·중앙) | 온라인 포털 (`online: true`, 지도 핀 없음) | — | `source = 보조금24` (전체), `agencyId = gov24-portal`인 전국 항목은 이 칩으로도 함께 걸림 |

- 보조금24로 들어온 강남구·서울시 혜택은 `agencyId`(`gangnam-gu-office`·`seoul-city-hall`)로 각 관공서 핀·기관 칩에 자동 연결됩니다. 앱의 `agencyMatchesNotice()`가 `agencyId`를 먼저 보고, 없으면 기존처럼 `source`/`subSource`로 맞춥니다.

- 좌표·주소·전화·카카오맵 링크는 `maps places --country KR` (Kakao Map 기본)로 조회한 값입니다.
- 개포1동 주민센터는 공식 주소(선릉로 35)를 지오코딩한 Kakao 좌표를 씁니다. Google Maps가 주는 37.5200, 127.0439는 실제 위치와 달라 제외했습니다.
- 지도 핀: 기관명 라벨 + 현재 분류·검색어 기준 소식 건수 뱃지. 핀(또는 지도 아래 관공서 칩)을 누르면 핀이 강조되고 배너(기관명·주소·거리·전체 보기)와 목록이 그 기관만으로 좁혀집니다.
- `📍 내 위치 찾기`: Geolocation으로 파란 점(정확도 원 포함)을 찍고 각 관공서까지의 거리(`350m`, `1.2km`)를 관공서 칩·배너·핀 마우스 오버에 표시합니다. 권한이 이미 허용된 경우에만 첫 로드 때 자동으로 위치를 확인합니다. 거부/실패 시에는 개포동 일대를 기본으로 보여주고 안내 문구만 띄웁니다.
- 기본 화면: 모바일(폴드8 336px)은 서울시청을 뺀 지도 핀에 맞춘 축척(서울시청은 칩으로 이동), PC(1000px 이상)는 왼쪽 고정 지도 + 오른쪽 목록 2단 레이아웃으로 지도 핀 10곳을 한 화면에 담습니다.
- 기관 칩(전체/강남구청/보건소/개포동/서울시/육아지원센터/가족센터/도서관/몽땅정보통/보조금24)·분류 칩·검색어·빠른 태그와 함께 동작하며, 1:1인 기관 칩(강남구청·보건소·서울시·육아지원센터·가족센터·도서관·몽땅정보통·보조금24)은 해당 관공서(온라인 포털 포함) 선택과 같습니다. 강남구청·보건소·서울시 핀/칩을 고르면 기존 게시판 공지와 함께 보조금24의 해당 지자체 혜택이 같이 보입니다.
- 카드의 **📍 지도에서 보기**는 그 공지를 담당하는 관공서를 선택하고 핀으로 이동합니다(모바일은 지도 패널로 스크롤). 몽땅정보통 지원사업 카드는 담당·신청(방법+신청처 링크)·대상·기간을 보여주고, 지도 핀이 없는 온라인 포털이라 지도 버튼은 붙지 않습니다.

## `docs/data/districts/{slug}.json` · `common.json` 구조 (예: 기존 통합 478건 기준)

```json
{
  "generatedAt": "2026-12-23T19:20:00+09:00",
  "total": 478,
  "sources": ["강남구청", "강남구 보건소", "개포동 주민센터", "서울시", "강남구육아종합지원센터", "강남구 가족센터", "개포도서관", "탄생육아 몽땅정보통", "보조금24"],
  "categories": ["공지", "행사·이벤트", "혜택·지원", "육아·보건"],
  "counts": { "강남구청": 33, "강남구 보건소": 20, "개포동 주민센터": 80, "서울시": 40, "강남구육아종합지원센터": 14, "강남구 가족센터": 66, "개포도서관": 10, "탄생육아 몽땅정보통": 53, "보조금24": 162 },
  "latest": { "강남구청": "2026-12-23", "...": "..." },
  "categoryCounts": { "공지": 75, "행사·이벤트": 61, "혜택·지원": 225, "육아·보건": 117 },
  "windowDays": 180,
  "dataGoKrKeyConfigured": true,
  "notices": [
    {
      "id": "hc-1076753",
      "title": "…",
      "source": "강남구 보건소",
      "subSource": "보건소 공지",
      "category": "육아·보건",
      "publishedAt": "2026-12-21",
      "url": "https://health.gangnam.go.kr/web/community/notice/1076753/view.do",
      "summary": "…",
      "office": "강남구 보건소",
      "apply_method": "모집기간 내 전화 혹은 방문 신청 (02-3423-7007)",
      "target": "강남구민",
      "period": "2027. 1. 11.(월) ~ 1. 15.(금) 18:00까지"
    },
    {
      "id": "gov24-322000000107",
      "title": "강남구 산후건강관리비용 지원사업(본인부담금 환급)",
      "source": "보조금24",
      "subSource": "강남구 · 임신·출산",
      "category": "혜택·지원",
      "publishedAt": "2026-12-23",
      "hideDate": true,
      "url": "https://plus.gov.kr/portal/benefitV2/benefitTotalSrvcList/benefitSrvcDtl?svcSeq=1001448&bnefType=all&svcId=322000000107",
      "summary": "산모신생아 건강관리 바우처 이용이 끝난 출산가정에 본인부담금 지원",
      "office": "서울특별시 강남구 건강관리과",
      "agencyId": "gangnam-gu-office",
      "rank": 3000013594,
      "apply_method": "정부24 온라인 신청 · 방문 신청",
      "apply_url": "https://plus.gov.kr/portal/benefitV2/benefitTotalSrvcList/benefitSrvcDtl?svcSeq=1001448&bnefType=all&svcId=322000000107",
      "target": "신청일 기준 1년 전부터 부 또는 모가 주민등록상 강남구에 신청일까지 계속 거주 …",
      "period": "상시 신청"
    }
  ]
}
```

선택 필드 `office`(담당 기관·부서), `apply_place`(신청처), `apply_url`, `apply_method`, `target`, `period`는 원문·게시판 메타데이터에서 확인된 항목만 채웁니다. `hideDate: true`는 날짜 없는 상시 혜택(몽땅정보통 지원사업·보조금24)으로 카드 날짜를 숨기고 정렬에서 날짜 있는 공지 뒤로 보냅니다. `agencyId`(보조금24만)는 지도 핀·관공서 칩 연결용, `rank`는 같은 날짜 안 정렬용(강남구→서울시→전국, 조회수 순)입니다.

## 로컬에서 실행

```bash
pip install -r requirements.txt
python3 scripts/collect.py            # 공식 사이트에서 새로 수집 → docs/data/ (25개 구 + common + index)
python3 -m http.server 8000 --directory docs
# 브라우저에서 http://localhost:8000/ 열기

# Playwright 검증·캡처 (로컬 또는 --url https://notice.mohading.com/)
LD_LIBRARY_PATH=/workspace/pwlibs/usr/lib/x86_64-linux-gnu python3 scripts/verify_seoul25.py
```

`python3 scripts/collect.py --skip-detail`로 실행하면 상세 본문 요약(강남구청·보건소 상세 페이지 요청)을
건너뛰어 빠르게 동작을 확인할 수 있습니다.

## 보조금24 Open API 연동 (`DATA_GO_KR_KEY`)

행정안전부 보조금24 Open API `https://api.odcloud.kr/api/gov24/v3/serviceList` (전국 약 1만 8백 건)를
`scripts/collect.py`의 `collect_datagokr_benefits()`가 호출해 **서울 25개 자치구 840건 + 서울시 본청 45건 + 중앙부처 핵심 생활 혜택 99건(합계 984건)**을 분류해 싣습니다(자치구 항목은 그 구 JSON, 서울시·전국은 `common.json`).
- 인증키는 환경변수 `DATA_GO_KR_KEY`로만 읽고, 요청 파라미터에만 씁니다. 코드·JSON·README·로그에는 남기지 않으며, API 오류를 출력할 때도 예외 원문(요청 URL 포함 가능) 대신 형식 이름만 남깁니다.
- 키가 없으면 보조금24 단계만 건너뛰고 나머지 출처는 그대로 수집합니다(`dataGoKrKeyConfigured: false`).
- 선별 규칙(강남구 18 · 서울시 45 · 전국 99)은 위 "수집 출처" 표 아래 설명과 코드의 `GOV24_*` 상수를 참고하세요.
- 항목 매핑: `title`=서비스명, `summary`=서비스목적요약, `office`=소관기관명+부서명, `apply_method`=신청방법(`||` 다중값을 `방문 신청 · 온라인 신청`처럼 정리), `apply_place`=접수기관(있는 경우), `apply_url`·`url`=상세조회URL, `target`=지원대상(110자 요약), `period`=신청기한(80자 요약), `hideDate: true`.

## 서울 열린데이터광장 Open API 연동 (`SEOUL_DATA_KEY`)

- `scripts/seoul_openapi.json` — 2026-12-23에 data.seoul.go.kr 공식 Open API 명세(`openApiView.do`)와 샘플 응답으로 **전수 조사한 100개 서비스**를 등록했습니다(구청 31 · 보건소 19 · 육아종합지원센터 11 · 동 주민센터 38 · 서울시 1). 모든 서비스의 `SERVICE`명·출력 필드는 공식 명세에서 직접 확인했습니다(추측 없음).
- `collect_seoul_openapi()` — 환경변수 `SEOUL_DATA_KEY`가 있을 때만 호출하고 `collect=true`인 서비스만 돌립니다. 응답의 날짜를 `YYYY-MM-DD`로 정규화해 최근 180일만 싣고, 기존 게시판·몽땅정보통·보조금24 수집분과 URL 정규화 또는 (구, 제목, 날짜)로 겹치면 건너뜁니다. 인증키는 URL 경로에만 쓰고 코드·JSON·로그에 남기지 않습니다(오류 출력은 형식 이름만).
- 기본 활성(`collect=true`, 샘플 응답으로 최신 글이 최근임을 확인) 8개: `EpBoardViewNT`(은평구청) · `EpBoardViewPbhlthNt`(은평구 보건소) · `YdpNewsNoticeList`(영등포구청) · `YdpNewsHealthList`(영등포구 보건소) · `YsChldcrNotice`(용산구육아종합지원센터) · `YcChldcrNotice`(양천구육아종합지원센터) · `GwanakEduNewsList`(관악구육아종합지원센터) · `NowonHealthNoticeList`(노원구 보건소).
- 나머지 서비스는 `collect=false`로만 등록해 두었습니다(게시판 HTML로 이미 수집 중이거나, 샘플 최신 글이 2017~2022년이라 갱신이 멈춘 서비스 — `note` 필드 참고). `collect`를 `true`로 바꾸면 자동으로 병합됩니다.
- 같은 `openapi.seoul.go.kr:8088`을 쓰는 서비스 중 **은평구청 고시공고**는 공공데이터포털 `15128306`(API 유형 **LINK**, 데이터 포털 인증키가 아니라 서울 열린데이터광장 키가 필요)이 가리키는 `EminwonPblanc`입니다. `collect_eunpyeong_datagokr()`가 `DATA_GO_KR_KEY`+`SEOUL_DATA_KEY` 둘 다 있을 때만 확인하도록 열어 두었고, 샘플 최신 글이 2022-08-11이라 기본은 `collect=false`입니다.
- 현재 data.seoul.go.kr에 Open API가 **없는** 기관은 `missing`에 기록했습니다 — 구청: 용산·광진·성북·강북·서대문·마포 / 보건소: 종로·중구·용산·광진·강북·도봉·마포·구로·강남 / 육아종합지원센터: 18개 구(강남·관악·금천·서대문·서초·양천·용산만 있음).

## 자동 갱신

- **GitHub Actions `.github/workflows/update.yml`** — 매일 07:17 KST(UTC 22:17) 자동(`schedule`) + 수동(`workflow_dispatch`)으로 `scripts/collect.py`를 돌려 `docs/data/`·`docs/sitemap.xml`이 바뀌면 커밋·푸시합니다. Secrets `DATA_GO_KR_KEY`·`SEOUL_DATA_KEY`가 비어 있어도 그 단계만 건너뛰고 실패하지 않습니다.
  - ⚠️ GitHub App 연결 토큰에 `workflows` 권한이 없어 이 워크플로 파일은 `git push`가 거부되었습니다. 저장소 GitHub 웹 화면에서 `.github/workflows/update.yml` 새 파일을 만들고 로컬 체크아웃의 같은 경로 파일 내용을 붙여넣어야 합니다.
  - 수동 테스트: `gh workflow run update.yml -R ljinseob-collab/local-notice-hub`
- 매일 오전 7:40(KST) 앱의 로컬 `scheduled-action`(🏛️ 매일 관공서 공지 자동 수집)도 같은 스크립트를 실행합니다(로컬 샌드박스는 `openapi.seoul.go.kr:8088` 포트가 막혀 있어 서울 열린데이터광장 단계는 GitHub Actions에서만 돕니다).
- `workflow/update.yml`은 예전 템플릿 자리이며 `.github/workflows/update.yml`을 가리키는 안내만 남겼습니다.

## 배포

- GitHub Pages: `main` 브랜치의 `docs/` 폴더를 소스로 배포
- 빌드 과정 없는 정적 파일(HTML/CSS/JS/JSON)

## v2 1단계 — 💸 놓치면 아까운 혜택 탭 (2026-12-25)

- 화면은 두 탭입니다: **💸 놓치면 아까운 혜택**(기본) / **📢 동네 소식·행사**(기존 지도 핀·기관 칩·분류 칩·검색·공지 카드 화면을 그대로 이관). 탭·필터 선택은 `localStorage`(`notice-v2-filters-v1`)에만 저장됩니다.
- 혜택 탭 칩 3줄: 생애주기(`전체`·임신/출산·영유아·청년·중장년·어르신) / 조건·가구(`전체`·누구나·신혼/다자녀·무주택·소상공인·취약계층) / 신청 방식(`전체`·온라인 가능·방문 필요). 기본값과 달라지면 `↺ 조건 초기화`가 나타나고, 상단 `내가 놓친 혜택 N건`은 조건에 맞는 혜택 수(목록은 30건씩 더 보기)입니다.
- 혜택 카드 = `gov24-*`(보조금24) 전체 + 탄생육아 몽땅정보통 지원사업(`subSource ≠ 공지사항`). 각 항목의 `benefit` 객체에 카드 문구·태그가 들어갑니다: `benefitBadge`(혜택값 배지) · `qualBadge`(자격·소득 배지) · `headline` · `apply`(online/visit/auto/phone) · `life` · `cond` · `who` · `how` · `region` · `sourceLabel` · `order`(수동 오버라이드가 있으면 정렬 우선) · `manual`.
- `docs/data/benefit-tags.json` — 수동 오버라이드(자동 추출보다 우선). `items`는 `gov24-<서비스ID>`, `umppa`는 몽땅정보통 지원사업 제목 포함 문자열, `skip`은 중복이라 카드에서 뺄 몽땅정보통 제목. 강남구 18건 + 서울·전국 16건 + 몽땅정보통 11건 = 45건을 시안 문구로 큐레이션했습니다.
- `docs/data/gov24-detail.json` — 보조금24 `serviceDetail` 응답 증분 캐시(공개 데이터, **인증키 없음**). `attach_gov24_details()`가 신규 서비스ID·`수정일시` 변경분만 단건 조회(6스레드, 하루 1회면 신규·변경분만)하고, 조회 실패 시 예전 캐시를 그대로 씁니다. 붙는 필드: `지원내용`·`지원대상`·`선정기준`·`구비서류`·`문의처`·`접수기관명`·`온라인신청사이트URL`·`지원유형`·`신청방법상세`.
- 자동 정리 규칙: `benefit_money_badge()`(최대·월·범위·% 할인/감면·무료·금액), `benefit_qual_badge()`(나이·중위소득·거주기간·무주택·기초수급 등, '제외' 문구 무시), `benefit_life_tags()` / `benefit_cond_tags()` / `benefit_apply_tags()`. 금액이 없으면 `지원유형`으로 보완합니다.
- 검증: `python3 scripts/test_fallback.py`(18개) · `python3 scripts/test_benefit_tags.py`(8개) · `python3 scripts/screenshot.py`(1280/336 넘침 0, 필터·localStorage 유지·상세 토글, 소식 탭 지도 핀 10·필터·검색·더 보기).

## v3 — 이름·탭 개편 + 7일 `NEW` · `마감 D-7` 배지 (2026-12-28)

- **이름·부제·탭**: 사이트 제목·OG·히어로 `<h1>`을 **`우리 동네 지원금·혜택·행사`**로, 탭 라벨은 **`💸 지원금·혜택`** / **`📢 동네소식·행사`**(id·`data-view`·GA4 이벤트 7개는 그대로). 부제(`신청 안 하면 못 받는 서울 25개 구 2,698건`)는 v4에서 화면에서 뺐습니다(메타 description에는 유지).
- **`NEW` (7일)**: 일반 소식은 `publishedAt`, `hideDate: true`(보조금24·몽땅정보통 상시) 항목은 `firstSeenAt` 기준 오늘(KST)까지 7일 이내면 표시. `docs/data/first-seen.json`(id → 최초 발견일, `baselineDate`)을 영속 보관하고, `collect.py`의 `apply_first_seen()`이 매일 새로 등장한 hideDate 항목만 오늘 날짜로 기록합니다. 최초 배포 때(2026-12-28) 기존 1,016건은 `baselineDate`로 백필해 전부 NEW로 뜨지 않습니다(`firstSeenAt <= baselineDate`는 제외, `districts-index.json`의 `firstSeenBaseline` 사용).
- **`마감 D-7`**: `period`에서 확실히 읽히는 종료 날짜만 `parse_deadline()`이 `deadline`(YYYY-MM-DD)으로 추출(범위 끝·해 넘김·`~ 날짜까지`, `YYYY-MM-DD`·`YYYY.MM.DD`·`YYYY년 M월 D일`·`'26.M.D`). `상시 신청`·`예산 소진 시까지`·월 단위·연도 없는 단독 날짜는 추정하지 않음. 화면은 오늘 기준 D-0(`마감 D-Day`, 진한 빨강) ~ D-7(`마감 D-3` 등)만 표시.
- **한 카드 최대 3개 배지**: 소식 카드 `마감 → NEW 중 1개 → 기관 → 분류`. 혜택 카드는 v4부터 왼쪽 묶음(자격 배지 + 7일 배지)이 최대 3개이고, 금액 배지(금색 박스)·신청 방식 배지(오른쪽)는 7일 배지와 무관하게 항상 표시됩니다.
- **재적용 CLI**: `python3 scripts/collect.py --reapply-meta` — 크롤링 없이 저장된 `docs/data` JSON에 `deadline`·`firstSeenAt`·`benefit-tags.json` 오버라이드만 다시 적용합니다.
- **송파·서초 문구 4건 압축**(`benefit-tags.json`): `gov24-O00087000001` `저소득 고등 100만·대학 200만 원, 특기생 초 30·중 50·고 100만 원, 성적우수 고등 100만 원` / `gov24-323000000115` `장애인활동지원 월 60·100·150시간형 추가` / `gov24-321000000111` `미취학아동 충치예방 불소도포` / `gov24-321000000110` `서초구 내 이사 시 이사비 최대 20만 원`.
- 검증: `python3 scripts/test_badges.py`(6개) · `test_benefit_tags.py`(12개) · `test_fallback.py`(18개), 라이브 PC 1280×900·모바일 336×740.

## v4 — UI 군더더기 제거·7일 배지 분리 (2026-12-28)

- **지역 선택 안내 줄(`#districtHint`)**: 드롭다운 옆에 선택한 자치구에서 실제로 수집된 게시판 종류만 표시합니다(`강남구 · 구청·보건소·주민센터·육아종합지원센터·가족센터·도서관`, `송파구 · 구청·보건소`, `용산구 · 육아종합지원센터`). `서울 전체`는 하드코딩 대신 25개 구 색인에 실제로 잡힌 게시판 종류의 합집합을 씁니다(`서울 25개 자치구 전체 · 구청·보건소·주민센터·육아종합지원센터·가족센터·도서관`). 동 이름(개포동 등)은 노출하지 않습니다.
- **상단 부제 삭제**: `신청 안 하면 못 받는 서울 25개 구 2,698건` 줄(`#headDesc`·`#subtitleCount`)을 화면에서 제거했습니다.
- **결과 배너 간소화**: `내가 놓친 혜택` 라벨과 `지금 고른 조건: …` 설명 줄(`#missedSub`)을 빼고 건수(`174건`, `#missedCount`)만 남겼습니다. 필터를 바꾸면 건수는 그대로 갱신됩니다.
- **필터 박스 안내 줄 삭제**: `.bf-hint`(칩 설명·저장 안내) 줄을 제거했습니다.
- **7일 배지 옆에 따로 표시**: 혜택 카드 왼쪽 배지 묶음(`.bbadges`, `flex-wrap: wrap; gap: 6px`)에 자격 배지(`중위 180% 이하`·`강남구 출산부`·`강남구 1년+ 남성 육아휴직자` 등)를 먼저 두고 그 오른쪽에 `NEW`·`마감 D-N`을 나란히 붙입니다. 7일 배지가 3개 한도를 먼저 차지해 자격 배지가 사라지던 문제를 고쳤습니다(예: `아빠 육아휴직장려금 지원` → `강남구 1년+ 남성 육아휴직자` + `마감 D-3`).
- **검증 스크립트 보정**: `scripts/screenshot.py`·`scripts/verify_seoul25.py`의 기관·분류 배지 검사가 7일 배지를 건너뛰도록 고쳤습니다.
- 검증: 라이브 전 25개 구 + 서울 전체 안내 줄 일치, PC 1280×900·모바일 336×740 가로 넘침 0·콘솔 에러 0, `scripts/screenshot.py`·`test_badges.py`·`test_benefit_tags.py`·`test_fallback.py` 통과.
