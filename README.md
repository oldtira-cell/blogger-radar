# 📡 파워블로거 레이더

분야별 파워블로거의 **실제 공개 글**을 모아, 그들이 *어떤 주제로 어떻게 쓰는지*를 숫자로 보여 주는 웹앱입니다.
글을 쓸 때 "이 분야 잘 쓰는 사람들은 몇 자에, 소제목 몇 개, 어떤 제목을 쓰는가"를 바로 참고할 수 있습니다.

- 라이브: <https://oldtira-cell.github.io/blogger-radar/>
- 데이터: `data/radar.json` (매일 자동 갱신)
- 자동 수집: GitHub Actions (매일 06:00 KST)

## 분야

| 분야 | 설명 |
| --- | --- |
| 💰 finance | 재테크 · 주식 · 코인 |
| 🤖 ai_monetize | AI · IT · 부업 · 수익화 |
| 🐱 pet_cat | 반려동물 · 고양이 · 일상 |

## 화면에서 볼 수 있는 것

- **요즘 이렇게 씁니다(참고 가이드)** — 분야별 인기 키워드, 평균 글자 수·소제목·이미지 수, 자주 쓰이는 제목 공식(실제 제목 예시 포함), 바로 참고할 구성 팁
- **수집된 글 & 구조 분석** — 글마다 본문 요약, 자수, 소제목 수, 이미지 수, 제목 패턴, 키워드. 카드를 누르면 상세 모달에서 "이 글에서 참고할 점"과 원문 링크
- **발굴된 파워블로거** — 최근 활동이 활발하고 분야에 맞는 글을 쓰는 블로그 목록(평균 자수·이미지·키워드)
- 검색, 정렬(최신·글자수·이미지·소제목), 플랫폼 필터, ⭐ 북마크와 내 참고 메모(브라우저 localStorage 저장)

## 어떻게 모으나

`scripts/collect.py` — 파이썬 표준 라이브러리만 사용(설치할 패키지 없음).

1. **발굴**
   - 네이버 블로그 검색(`search.naver.com`)으로 분야 검색어별 최신 글을 찾아 블로그 후보를 뽑고, 여러 검색어에 반복 등장하는 블로그를 우선합니다.
   - 티스토리 공식 검색 API(`www.tistory.com/api/v1/search/posts`)로 분야별 글·블로그를 찾고, 좋아요가 많은 글을 쓴 블로그를 우선합니다.
   - `data/seeds.json`의 씨앗 블로그와 지난 실행에서 발굴한 `data/bloggers.json`을 함께 확인합니다.
2. **검증** — 후보마다 RSS(네이버 `rss.blog.naver.com`, 티스토리 `/rss`, 구글 블로거 `feeds/posts/default`)를 읽어 최근 발행일·글 수·분야 적합도·글 길이·좋아요로 점수를 매기고, 활동이 끊긴 블로그는 제외합니다.
3. **분석** — 글 본문 HTML에서
   - 자수(공백 포함/제외), 이미지 수
   - 소제목·강조 구분 수(네이버: 스마트에디터 '소제목' 컴포넌트 + 인용구 / 티스토리·블로거: h1~h6 + 인용구 + 문단 전체가 굵은 짧은 줄)
   - 제목 패턴(질문형·숫자·리스트형·비교·분석형·후기·경험형·정보·가이드형)
   - 핵심 키워드(블로거가 붙인 태그 + 본문 빈도), 본문 앞부분 문장으로 만든 2~3문장 요약
   을 계산합니다.
4. **저장** — `data/radar.json`(화면용)과 `data/bloggers.json`(발굴 누적)에 기록합니다.

> 가짜 데이터는 쓰지 않습니다. 수집이 실패한 블로그는 조용히 빠지고, 화면에는 실제로 읽어낸 글만 나옵니다.

## 로컬에서 실행

```bash
python3 scripts/collect.py                       # 전체 분야
RADAR_FIELDS=finance RADAR_MERGE=1 python3 scripts/collect.py   # 한 분야만 갱신(기존 결과와 합침)
RADAR_MAX_BLOGS=6 RADAR_MAX_POSTS=3 python3 scripts/collect.py  # 가볍게 확인
python3 -m http.server 8000                      # index.html 미리보기 (http://localhost:8000)
```

환경 변수: `RADAR_FIELDS`, `RADAR_MERGE`, `RADAR_MAX_BLOGS`, `RADAR_MAX_POSTS`, `RADAR_TIME_BUDGET`(초)

## 구조

```
index.html                화면 (분야 탭 · 가이드 · 글/블로거 뷰 · 모달)
assets/styles.css         스타일 (라이트/다크, 모바일 대응)
assets/app.js             화면 로직 (필터·정렬·북마크·메모)
scripts/collect.py        수집 · 분석 스크립트
data/radar.json           수집 결과 (Actions가 매일 갱신)
data/bloggers.json        발굴된 블로그 누적 목록
data/seeds.json           분야별 씨앗 블로그
.github/workflows/collect.yml   매일 06:00 KST 자동 수집
verification/             실브라우저 검증 스크린샷
```

## 참고

- 원문 저작권은 각 블로거에게 있습니다. 이 앱은 제목·요약·구조 수치만 보여 주고, 읽기는 원문 링크로 넘깁니다.
- 요약은 본문 앞부분 문장을 뽑아 만든 **추출 요약**입니다(AI 생성 요약 아님).
- 글 구조 지표는 HTML 마크업을 기준으로 센 값이라, 블로거의 편집 방식에 따라 실제보다 적거나 많게 잡힐 수 있습니다.
