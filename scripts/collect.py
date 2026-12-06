#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
파워블로거 레이더 — 실제 공개 블로그 수집 · 구조 분석기

- 네이버 블로그 검색 + RSS, 티스토리 RSS, 구글 블로거(blogspot) 피드에서
  실제 글을 모아 글자 수 / 소제목 / 이미지 / 제목 패턴 / 키워드를 계산한다.
- 외부 패키지 없이 파이썬 표준 라이브러리만 사용한다 (GitHub Actions 대응).
- 결과: data/radar.json, data/bloggers.json
"""

import json
import os
import re
import sys
import time
import html as html_mod
import random
import threading
import urllib.request
import urllib.parse
import urllib.error
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
KST = timezone(timedelta(hours=9))

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}

# ---------------------------------------------------------------------------
# 분야 설정
# ---------------------------------------------------------------------------

FIELDS = [
    {
        "id": "finance",
        "emoji": "💰",
        "label": "재테크 · 주식 · 코인",
        "queries": ["재테크", "주식 투자", "비트코인", "ETF 투자", "배당주", "미국주식"],
        "match": ["주식", "코인", "재테크", "투자", "비트", "ETF", "배당", "금리", "달러",
                  "환율", "부동산", "펀드", "증권", "채권", "리츠", "코스피", "나스닥",
                  "가상자산", "연금", "적금", "종목", "공모주", "ISA", "배당금", "시세"],
    },
    {
        "id": "ai_monetize",
        "emoji": "🤖",
        "label": "AI · IT · 부업 · 수익화",
        "queries": ["AI 부업", "챗GPT 활용", "블로그 수익화", "부업 추천", "AI 툴", "앱테크"],
        "match": ["AI", "인공지능", "부업", "수익", "챗GPT", "ChatGPT", "GPT", "블로그",
                  "유튜브", "앱테크", "자동화", "노코드", "프롬프트", "콘텐츠", "애드센스",
                  "Claude", "클로드", "생산성", "수익화", "쇼츠", "클립", "재테크"],
    },
    {
        "id": "pet_cat",
        "emoji": "🐱",
        "label": "반려동물 · 고양이 · 일상",
        "queries": ["고양이 키우기", "반려묘 일상", "고양이 사료", "고양이 건강", "집사 일상", "고양이 입양"],
        "match": ["고양이", "냥", "반려동물", "반려묘", "집사", "캣", "사료", "모래",
                  "스크래처", "묘", "수의사", "동물병원", "입양", "유기묘", "털", "캣타워",
                  "간식", "중성화", "냥이", "고양"],
    },
]

FIELD_BY_ID = {f["id"]: f for f in FIELDS}

# 요청 조절 / 안전장치
REQUEST_INTERVAL = 0.35      # 요청 사이 최소 간격(초)
MAX_REQUESTS = 420           # 한 번 실행에서 보낼 최대 요청 수
MAX_CANDIDATES_PER_FIELD = 38
MAX_BLOGS_PER_FIELD = int(os.environ.get("RADAR_MAX_BLOGS", "10"))
MAX_POSTS_PER_BLOG = int(os.environ.get("RADAR_MAX_POSTS", "5"))
MIN_POSTS_PER_FIELD = 18
DEAD_AFTER_DAYS = 200        # 이 기간 새 글이 없으면 후보에서 제외

STATS = {"requests": 0, "errors": 0}
_last_request_at = 0.0
_throttle_lock = threading.Lock()
FIELD_WORDS = {}   # field_id -> {단어: 빈도} 본문 전체에서 센 실제 단어 빈도


def log(msg):
    print(msg, flush=True)


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

def http_get(url, timeout=20, referer=None):
    """GET 요청. 실패하면 None. 요청 간격을 자동으로 벌린다."""
    global _last_request_at
    if STATS["requests"] >= MAX_REQUESTS:
        return None
    for attempt in range(2):
        # 동시에 여러 블로그를 확인하더라도 사이트를 두드리는 속도는 일정하게 유지한다
        with _throttle_lock:
            wait = REQUEST_INTERVAL + random.uniform(0, 0.2) - (time.time() - _last_request_at)
            if wait > 0:
                time.sleep(wait)
            _last_request_at = time.time()
        headers = dict(HEADERS)
        if referer:
            headers["Referer"] = referer
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                _last_request_at = time.time()
                STATS["requests"] += 1
                charset = resp.headers.get_content_charset() or "utf-8"
                try:
                    return raw.decode(charset, "ignore")
                except LookupError:
                    return raw.decode("utf-8", "ignore")
        except Exception as exc:  # noqa: BLE001 - 외부 사이트는 언제든 실패할 수 있다
            _last_request_at = time.time()
            STATUS["last_error"] = "%s %s" % (url, exc)
            if attempt == 0:
                time.sleep(1.0)
    STATS["errors"] += 1
    return None


STATUS = {"last_error": ""}


# ---------------------------------------------------------------------------
# HTML 분석
# ---------------------------------------------------------------------------

RE_SCRIPT = re.compile(r"<(script|style|iframe)\b[^>]*>.*?</\1>", re.S | re.I)
RE_COMMENT = re.compile(r"<!--.*?-->", re.S)
RE_IMG = re.compile(r"<img\b[^>]*>", re.I)
RE_P = re.compile(r"<p\b[^>]*>(.*?)</p>", re.S | re.I)
RE_H = re.compile(r"<h[1-6]\b", re.I)
RE_BLOCKQ = re.compile(r"<blockquote\b", re.I)
RE_SE_SECTION_TITLE = re.compile(r'class="se-component se-sectionTitle', re.I)
RE_TAG = re.compile(r"<[^>]+>")
RE_WS = re.compile(r"[ \t\u00a0]+")


def strip_html(fragment):
    """태그를 지우고 읽을 수 있는 텍스트로 만든다. 문단 경계는 줄바꿈으로 남긴다."""
    s = RE_COMMENT.sub("", fragment)
    s = RE_SCRIPT.sub("", s)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"</(p|div|li|h[1-6]|tr|blockquote|section|article)>", "\n", s, flags=re.I)
    s = re.sub(r"<hr\b[^>]*>", "\n", s, flags=re.I)
    s = RE_TAG.sub("", s)
    s = html_mod.unescape(s)
    s = s.replace("\u200b", "").replace("\ufeff", "")
    lines = []
    for line in s.split("\n"):
        line = RE_WS.sub(" ", line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def extract_div(html_text, start_idx):
    """start_idx 위치의 <div ...> 부터 짝이 맞는 </div> 까지 잘라낸다."""
    if start_idx < 0:
        return ""
    depth = 0
    i = start_idx
    open_re = re.compile(r"<div\b", re.I)
    close_re = re.compile(r"</div\s*>", re.I)
    while i < len(html_text):
        o = open_re.search(html_text, i)
        c = close_re.search(html_text, i)
        if c is None:
            break
        if o is not None and o.start() < c.start():
            depth += 1
            i = o.end()
        else:
            depth -= 1
            i = c.end()
            if depth == 0:
                return html_text[start_idx:i]
    return html_text[start_idx:start_idx + 200000]


def count_images(fragment):
    n = 0
    for tag in RE_IMG.findall(fragment):
        m = re.search(r'src="([^"]+)"', tag, re.I)
        if not m:
            continue
        src = m.group(1).strip()
        if src.startswith("data:") or "blank.gif" in src or "spacer" in src:
            continue
        n += 1
    return n


def full_bold_paragraphs(clean):
    """문단 전체가 굵은 글씨인 짧은 줄 = 소제목/강조 구분으로 센다."""
    n = 0
    for block in RE_P.findall(clean):
        plain = strip_html(block).strip()
        if not (2 <= len(plain) <= 45):
            continue
        if not re.match(r"^\s*<(b|strong)\b[^>]*>.*</\1>\s*$", block, re.S | re.I):
            continue
        if plain.endswith((".", "!", "?", "다", "요", "음", "죠")):
            continue
        n += 1
    return n


def analyze_html(fragment, platform):
    """글 구조 지표 계산.

    heading_count = 소제목/강조 구분 수
      - 네이버: 스마트에디터 '소제목' 컴포넌트 + 인용구 + h1~h6
      - 티스토리·구글블로거: h1~h6 + 인용구 + 문단 전체가 굵은 짧은 줄
    """
    clean = RE_COMMENT.sub("", fragment)
    clean = RE_SCRIPT.sub("", clean)
    text = strip_html(clean)
    no_space = re.sub(r"\s", "", text)

    image_count = count_images(clean)
    heading_count = len(RE_H.findall(clean)) + len(RE_BLOCKQ.findall(clean))

    if platform == "네이버블로그":
        heading_count += len(re.findall(r'class="se-component se-sectionTitle', clean, re.I))
        heading_count += len(re.findall(r'class="se-component se-quotation', clean, re.I))
    else:
        heading_count += full_bold_paragraphs(clean)

    if heading_count > 80:
        heading_count = 80

    return {
        "text": text,
        "char_count": len(text),
        "char_count_no_space": len(no_space),
        "heading_count": heading_count,
        "image_count": image_count,
    }


# ---------------------------------------------------------------------------
# 피드 파싱
# ---------------------------------------------------------------------------

def localname(tag):
    return tag.split("}")[-1].lower()


def parse_xml_feed(xml_text):
    """RSSL 2.0 / Atom 피드를 공통 구조로 바꾼다."""
    out = {"title": "", "items": []}
    if not xml_text:
        return out
    try:
        root = ET.fromstring(xml_text.strip())
    except ET.ParseError:
        # 잘못된 엔티티 등으로 깨진 경우 정규식으로 최소 정보만 건진다
        titles = re.findall(r"<title><!\[CDATA\[(.*?)\]\]></title>", xml_text, re.S)
        if titles:
            out["title"] = titles[0].strip()
        return out

    channel = None
    for child in root:
        if localname(child.tag) == "channel":
            channel = child
            break
    container = channel if channel is not None else root

    for child in container:
        if localname(child.tag) == "title" and not out["title"]:
            out["title"] = (child.text or "").strip()

    entries = [c for c in container if localname(c.tag) in ("item", "entry")]
    for entry in entries:
        item = {"title": "", "link": "", "description": "", "published": "",
                "tags": [], "categories": []}
        for field in entry:
            name = localname(field.tag)
            value = (field.text or "").strip()
            if name == "title":
                item["title"] = value
            elif name == "link":
                href = field.get("href")
                if href and (field.get("rel") in (None, "alternate")):
                    item["link"] = href.strip()
                elif value:
                    item["link"] = value
            elif name in ("description", "summary", "content", "encoded"):
                if len(value) > len(item["description"]):
                    item["description"] = value
            elif name in ("pubdate", "published", "updated", "date"):
                if not item["published"]:
                    item["published"] = value
            elif name == "category":
                term = field.get("term") or value
                if term:
                    item["categories"].append(term.strip())
                if value and value != term:
                    item["categories"].append(value.strip())
            elif name == "tag":
                if value:
                    item["tags"].append(value.strip())
        if item["title"] or item["link"]:
            out["items"].append(item)
    return out


def parse_date(value):
    if not value:
        return None
    value = value.strip()
    try:
        dt = parsedate_to_datetime(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=KST)
        return dt.astimezone(KST)
    except Exception:  # noqa: BLE001
        pass
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z",
                "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(value[:len(value)], fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=KST)
            return dt.astimezone(KST)
        except Exception:  # noqa: BLE001
            continue
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})", value)
    if m:
        y, mo, d, h, mi, s = map(int, m.groups())
        return datetime(y, mo, d, h, mi, s, tzinfo=KST)
    return parse_korean_date(value)


def parse_korean_date(value):
    m = re.search(r"(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.?\s*(\d{1,2})?:?(\d{2})?", value or "")
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    h = int(m.group(4) or 0)
    mi = int(m.group(5) or 0)
    try:
        return datetime(y, mo, d, h, mi, tzinfo=KST)
    except ValueError:
        return None


def split_tags(values):
    out = []
    for value in values:
        for piece in re.split(r"[,/#|]", value):
            piece = piece.strip()
            if 2 <= len(piece) <= 24:
                out.append(piece)
    return out


# ---------------------------------------------------------------------------
# 블로그 소스
# ---------------------------------------------------------------------------

def naver_search(query, pages=1):
    """네이버 블로그 검색 결과에서 (블로그ID, 글번호) 를 뽑는다."""
    found = []
    for page in range(pages):
        url = ("https://search.naver.com/search.naver?ssc=tab.blog.all&sm=tab_jum"
               "&start=%d&query=%s" % (page * 10 + 1, urllib.parse.quote(query)))
        page_html = http_get(url)
        if not page_html:
            continue
        pairs = re.findall(
            r'data-url="https://blog\.naver\.com/([A-Za-z0-9_\-\.]+)/(\d{6,})"', page_html)
        if not pairs:
            pairs = re.findall(
                r'https?://(?:m\.)?blog\.naver\.com/([A-Za-z0-9_\-\.]+)/(\d{6,})', page_html)
        for blog_id, log_no in pairs:
            blog_id = blog_id.lower()
            if blog_id in ("postview.naver", "m", "www", "section"):
                continue
            found.append((blog_id, log_no))
    # 순서를 유지하며 중복 제거
    seen = set()
    unique = []
    for pair in found:
        if pair in seen:
            continue
        seen.add(pair)
        unique.append(pair)
    return unique


def tistory_search_posts(query):
    """티스토리 공식 검색 API 로 (블로그 주소, 좋아요 수) 를 모은다."""
    url = ("https://www.tistory.com/api/v1/search/posts?keyword=%s&page=1"
           % urllib.parse.quote(query))
    text = http_get(url)
    if not text:
        return []
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    out = []
    for entry in (data.get("data") or {}).get("searchedEntries") or []:
        blog_url = (entry.get("blogUrl") or "").strip()
        m = re.match(r"https?://([A-Za-z0-9\-]+\.tistory\.com)", blog_url)
        if not m:
            continue
        out.append((m.group(1), int(entry.get("likeCount") or 0)))
    return out


def load_blog_feed(platform, ident):
    """블로그 하나의 최근 글 목록을 가져온다."""
    if platform == "네이버블로그":
        text = http_get("https://rss.blog.naver.com/%s.xml" % ident)
        feed = parse_xml_feed(text)
        name = feed["title"] or ident
        items = feed["items"][:30]
        for item in items:
            item["tags"] = split_tags(item.get("tags", []) + item.get("categories", []))
        return {"name": name, "items": items,
                "rss_url": "https://rss.blog.naver.com/%s.xml" % ident,
                "url": "https://blog.naver.com/%s" % ident}

    if platform == "티스토리":
        text = http_get("https://%s/rss" % ident)
        feed = parse_xml_feed(text)
        if not feed["items"]:
            return None
        name = feed["title"] or ident
        items = feed["items"][:30]
        for item in items:
            item["tags"] = split_tags(item.get("categories", []) + item.get("tags", []))
        return {"name": name, "items": items,
                "rss_url": "https://%s/rss" % ident,
                "url": "https://%s/" % ident}

    if platform == "구글블로거":
        url = ("https://%s/feeds/posts/default?alt=json&max-results=25" % ident)
        text = http_get(url)
        if not text:
            return None
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return None
        feed = data.get("feed", {})
        name = (feed.get("title") or {}).get("$t") or ident
        items = []
        for entry in feed.get("entry", []):
            link = ""
            for l in entry.get("link", []):
                if l.get("rel") == "alternate":
                    link = l.get("href", "")
            items.append({
                "title": (entry.get("title") or {}).get("$t", ""),
                "link": link,
                "description": (entry.get("content") or entry.get("summary") or {}).get("$t", ""),
                "published": (entry.get("published") or {}).get("$t", ""),
                "tags": [c.get("term", "") for c in entry.get("category", []) if c.get("term")],
                "categories": [],
            })
        return {"name": name, "items": items, "rss_url": url,
                "url": "https://%s/" % ident}
    return None


def fetch_naver_post(blog_id, log_no):
    """네이버 블로그 글 본문 HTML 을 가져온다."""
    url = ("https://blog.naver.com/PostView.naver?blogId=%s&logNo=%s"
           % (blog_id, log_no))
    page = http_get(url, referer="https://blog.naver.com/%s" % blog_id)
    if not page:
        return None
    title = ""
    m = re.search(r'property="og:title"\s+content="([^"]*)"', page)
    if m:
        title = html_mod.unescape(m.group(1)).strip()
    if not title:
        m = re.search(r"<title>(.*?)</title>", page, re.S)
        if m:
            title = html_mod.unescape(m.group(1)).split(" : ")[0].strip()

    fragment = ""
    idx = page.find("se-main-container")
    if idx > 0:
        start = page.rfind("<div", 0, idx)
        fragment = extract_div(page, start)
    if len(fragment) < 200:
        idx = page.find('id="postViewArea"')
        if idx > 0:
            start = page.rfind("<div", 0, idx)
            fragment = extract_div(page, start)
    if len(fragment) < 200:
        return None
    published = ""
    m = re.search(r'class="se_publishDate[^"]*"[^>]*>([^<]+)<', page)
    if m:
        published = m.group(1).strip()
    return {"title": title, "fragment": fragment, "published": published, "url": url}


# ---------------------------------------------------------------------------
# 글 분석
# ---------------------------------------------------------------------------

STOPWORDS = set("""
그리고 그러나 하지만 그래서 때문에 대한 위해 통해 경우 때문 이제 우리 저는 제가 여러분 정말 너무 아주 매우 진짜
있습니다 없습니다 합니다 했습니다 입니다 습니다 해서 하고 하는 되는 있다 없다 같아요 같습니다 것 같다 이번 오늘
지금 그런 이런 저런 무엇 어떤 어떻게 이렇게 저렇게 그렇게 또한 그리고도 즉 및 등 등등 정도 부분 내용 생각 이야기
사람 분들 때문에 대한에서는 으로에서 에서에게 보다 처럼 부터 까지 마다 조차 마저 밖에 뿐만 아니라 한번 다시 매우
이유 회사 상황 문제 정도 부분 내용 이야기 시간 하루 요즘 최근 관련 사용 다음 먼저 사실 느낌 마음 정도 오늘 이번
것이 있어요 보고 라고 하면서 위한 많이 조금 다시 아직 바로 여러 각각 특히 혹시 결국 지난 현재 무엇 어떤
따라 실제 보면 같이 대로 만큼 수준 이상 이하 개월 그것 저것 이것 우리나라 서로 매우 아주 정말 진짜
있는 같은 하나 직접 결과 다른 모두 가장 특히 함께 대한 통해 위해 점 중 위 더 잘 안 못 왜 좀 사실 역시 물론 또한 다만 하지만 그래서 그러면 그리고 이제
""".split())

RE_WORD = re.compile(r"[가-힣]{2,}|[A-Za-z][A-Za-z0-9\+\#\.\-]{1,}")

JOSA = ("에서는", "에게는", "으로는", "이라고", "라는", "이라는", "입니다", "에서", "에게",
        "으로", "까지", "부터", "보다", "에는", "에도", "하고", "하면", "해서",
        "을", "를", "이", "가", "은", "는", "의", "에", "도", "만", "와", "과", "로", "나")


def normalize_word(word):
    """한국어 조사 하나를 떼어 기본형에 가깝게 만든다 (과도한 절단 방지)."""
    w = word
    for suffix in JOSA:
        if len(w) - len(suffix) >= 2 and w.endswith(suffix):
            candidate = w[: -len(suffix)]
            # '고양이' -> '고양' 처럼 2글자로 줄어드는 경우는 그대로 둔다
            if len(candidate) >= 3 or re.search(r"[A-Za-z]", word):
                return candidate
            return w
    return w


def accumulate_words(field_id, text, title):
    """분야별로 실제 본문에 많이 나온 단어를 센다 (인사이트의 인기 키워드)."""
    counter = FIELD_WORDS.setdefault(field_id, {})
    for word in RE_WORD.findall(text or ""):
        w = normalize_word(word)
        if len(w) < 2 or w in STOPWORDS:
            continue
        if re.fullmatch(r"[0-9]+", w):
            continue
        if w.endswith(("했다", "한다", "된다", "이다", "있다", "없다")):
            continue
        counter[w] = counter.get(w, 0) + 1
    for word in RE_WORD.findall(title or ""):
        w = normalize_word(word)
        if len(w) >= 2 and w not in STOPWORDS:
            counter[w] = counter.get(w, 0) + 6


def extract_keywords(text, title, tag_list, limit=5):
    keywords = []
    for tag in tag_list or []:
        tag = re.sub(r"\s+", " ", tag).strip()
        if 2 <= len(tag) <= 20 and tag not in keywords:
            keywords.append(tag)
    if len(keywords) >= limit:
        return keywords[:limit]

    counter = {}
    for word in RE_WORD.findall(text or ""):
        w = word.strip()
        if len(w) < 2 or w in STOPWORDS:
            continue
        if re.fullmatch(r"[0-9]+", w):
            continue
        if w.endswith(("했다", "한다", "됩니다", "입니다", "습니다", "하는", "에서", "에게", "으로")):
            continue
        counter[w] = counter.get(w, 0) + 1
    for word in RE_WORD.findall(title or ""):
        if len(word) >= 2 and word not in STOPWORDS:
            counter[word] = counter.get(word, 0) + 4
    for word, _ in sorted(counter.items(), key=lambda kv: -kv[1]):
        if word not in keywords:
            keywords.append(word)
        if len(keywords) >= limit:
            break
    return keywords[:limit]


RE_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


def summarize(text, title, keywords, max_sentences=3, max_chars=240):
    """본문에서 앞부분 핵심 문장 2~3개를 뽑아 요약으로 쓴다."""
    body = re.sub(r"\s+", " ", text or "").strip()
    if not body:
        return ""
    raw = [s.strip() for s in RE_SENT_SPLIT.split(body) if s.strip()]
    sentences = []
    for s in raw:
        if len(s) < 18:
            continue
        if s.startswith(("안녕하세요", "반갑습니다", "오늘은", "이번 포스팅")) and len(sentences) == 0:
            # 인사말로 시작하면 다음 문장부터 (인사말 자체가 주제인 경우는 유지)
            if len(raw) > 1 and len(s) < 40:
                continue
        sentences.append(s)
    if not sentences:
        sentences = [s for s in raw if len(s) >= 8][:1]
    if not sentences:
        return body[:max_chars]

    picked = sentences[:2]
    # 키워드가 들어간 문장을 하나 더 붙인다
    if len(sentences) > 2:
        for s in sentences[2:6]:
            if any(k in s for k in keywords[:4]):
                picked.append(s)
                break
    out = ""
    for sentence in picked:
        candidate = (out + " " + sentence).strip()
        if len(candidate) > max_chars:
            if not out:
                out = candidate[:max_chars].rsplit(" ", 1)[0] + "…"
            break
        out = candidate
    return out or " ".join(picked)[:max_chars]


def title_pattern(title):
    t = (title or "").strip()
    if "?" in t or "？" in t or re.search(r"(까요|을까요|ㄹ까요|나요|인가요)$", t):
        return "질문형"
    if re.search(r"(vs\.?|VS|비교|차이|장단점|대신|어떤 게|무엇이 다를)", t):
        return "비교·분석형"
    if re.search(r"(\d+\s*(가지|개|종|선|단계|위|편|곳|일|시간|분|년|개월|배))", t) \
            or re.search(r"(TOP\s*\d+|BEST\s*\d+|베스트\s*\d+)", t, re.I) \
            or re.match(r"^\s*[\[\(]?\d+", t):
        return "숫자·리스트형"
    if re.search(r"(후기|리뷰|사용기|써봤|해봤|경험|실패담|솔직|다녀왔|만들어봤|운영기|3개월|한달|1년)", t):
        return "후기·경험형"
    return "정보·가이드형"


def field_match_score(text, field):
    text_l = (text or "").lower()
    hits = 0
    for word in field["match"]:
        if word.lower() in text_l:
            hits += 1
    return hits


def make_post_id(url):
    """북마크가 유지되도록 URL 에서 항상 같은 값을 만든다."""
    tail = url.rstrip("/").split("/")[-1]
    if tail.isdigit():
        return tail
    clean = re.sub(r"[^0-9A-Za-z]+", "", tail)
    if 3 <= len(clean) <= 40:
        return clean.lower()
    import hashlib
    return hashlib.md5(url.encode("utf-8")).hexdigest()[:10]


def build_post(field, blog, item, platform):
    """피드 항목 하나 → 분석된 글 레코드."""
    item = dict(item)
    fragment = item.get("description") or ""
    title = item.get("title") or ""
    published = parse_date(item.get("published"))

    if platform == "네이버블로그":
        m = re.search(r"/(\d{6,})", item.get("link", ""))
        log_no = m.group(1) if m else ""
        if not log_no:
            return None
        page = fetch_naver_post(blog["id"], log_no)
        if not page:
            return None
        title = title or page["title"]
        fragment = page["fragment"]
        if not published:
            published = parse_korean_date(page["published"])
        url = "https://blog.naver.com/%s/%s" % (blog["id"], log_no)
        post_id = "%s-%s" % (blog["id"], log_no)

    elif platform == "티스토리":
        if not fragment:
            page = http_get(item.get("link", ""))
            if page:
                idx = page.find("entry-content")
                if idx > 0:
                    start = page.rfind("<div", 0, idx)
                    fragment = extract_div(page, start)
        url = item.get("link", "")
        post_id = "%s-%s" % (blog["id"], make_post_id(url))
        if not fragment:
            return None

    else:  # 구글블로거
        url = item.get("link", "")
        post_id = "%s-%s" % (blog["id"], make_post_id(url))
        if not fragment:
            return None

    metrics = analyze_html(fragment, platform)
    if metrics["char_count"] < 250:
        return None

    text = metrics["text"]
    # 본문 첫머리에 제목이 다시 들어 있는 경우가 많아 중복을 걷어낸다
    flat_title = re.sub(r"\s+", " ", title).strip()
    if flat_title and text.startswith(flat_title):
        text = text[len(flat_title):].strip()

    keywords = extract_keywords(text, title, item.get("tags", []))
    summary = summarize(text, title, keywords)
    accumulate_words(field["id"], text, title)

    return {
        "id": post_id,
        "field": field["id"],
        "field_label": field["label"],
        "blogger_id": blog["id"],
        "blogger_name": blog["name"],
        "platform": platform,
        "title": re.sub(r"\s+", " ", title).strip(),
        "url": url,
        "published_at": published.isoformat() if published else "",
        "published_date": published.strftime("%Y-%m-%d") if published else "",
        "summary": summary,
        "char_count": max(len(text), metrics["char_count"] - len(flat_title) if flat_title else metrics["char_count"]),
        "char_count_no_space": metrics["char_count_no_space"],
        "heading_count": metrics["heading_count"],
        "image_count": metrics["image_count"],
        "title_pattern": title_pattern(title),
        "keywords": keywords,
        "reading_minutes": max(1, round(metrics["char_count"] / 500)),
    }


# ---------------------------------------------------------------------------
# 블로그 평가 / 발굴
# ---------------------------------------------------------------------------

def evaluate_blog(field, platform, ident, feed, origin, likes=0):
    """활동성·주제 적합도·글의 깊이로 파워블로거 점수를 매긴다."""
    if not feed or not feed.get("items"):
        return None
    now = datetime.now(KST)
    items = feed["items"]
    dated = []
    for item in items:
        dt = parse_date(item.get("published"))
        if dt:
            dated.append((dt, item))
    if not dated:
        return None
    dated.sort(key=lambda x: x[0], reverse=True)
    last_dt = dated[0][0]
    days_since = (now - last_dt).days

    recent = dated[:20]
    titles = " ".join(i.get("title", "") for _, i in recent)
    if is_blocked_text(feed.get("name", "") + " " + titles):
        return None
    tags = " ".join(" ".join(i.get("tags", [])) for _, i in recent)
    hits = field_match_score(titles + " " + tags, field)
    relevance = min(3.0, hits / 4.0)

    lengths = [len(strip_html(i.get("description", ""))) for _, i in recent]
    lengths = [l for l in lengths if l > 0]
    avg_len = sum(lengths) / len(lengths) if lengths else 0

    if days_since <= 7:
        recency = 5.0
    elif days_since <= 30:
        recency = 4.0
    elif days_since <= 90:
        recency = 2.5
    elif days_since <= DEAD_AFTER_DAYS:
        recency = 1.0
    else:
        recency = 0.0

    volume = min(2.0, len(items) / 12.0)
    depth = min(3.0, avg_len / 700.0)

    if relevance <= 0 and origin != "seed":
        return None
    if recency <= 0:
        return None
    if relevance <= 0 and days_since > 60:
        return None

    popularity = min(1.5, likes / 60.0)
    score = recency * 1.6 + relevance * 2.0 + depth * 0.8 + volume * 0.6 + popularity

    return {
        "id": ident,
        "name": feed.get("name") or ident,
        "platform": platform,
        "url": feed.get("url"),
        "rss_url": feed.get("rss_url"),
        "field": field["id"],
        "last_published_at": last_dt.isoformat(),
        "days_since_publish": days_since,
        "recent_post_count": len(items),
        "avg_feed_length": int(avg_len),
        "relevance_hits": hits,
        "score": round(score, 2),
        "origin": origin,
        "_items": dated,
    }


BLOCK_WORDS = ("분양", "카지노", "토토", "성인", "대리구매", "리셀", "도박", "불법",
               "먹튀", "작업대출", "무직자대출", "안전놀이터")


def is_blocked_text(text):
    lowered = (text or "").lower()
    return any(word in lowered for word in BLOCK_WORDS)


def is_blocked_name(ident):
    return is_blocked_text(ident)


def collect_candidates(field, registry):
    """네이버 검색 + 티스토리 검색 + 씨앗 목록 + 지난 실행에서 발굴된 블로그를 모은다."""
    candidates = []
    seen = {}

    def add(platform, ident, origin, likes=0):
        key = (platform, ident)
        if key in seen:
            seen[key]["likes"] = max(seen[key]["likes"], likes)
            return
        seen[key] = {"platform": platform, "id": ident, "origin": origin, "likes": likes}
        candidates.append(seen[key])

    # 1) 씨앗
    seeds = registry.get("seeds", {}).get(field["id"], {})
    for ident in seeds.get("naver", []):
        add("네이버블로그", ident, "seed")
    for ident in seeds.get("tistory", []):
        add("티스토리", ident, "seed")
    for ident in seeds.get("blogspot", []):
        add("구글블로거", ident, "seed")

    # 2) 지난 실행에서 자동 발굴된 블로그
    for blog in registry.get("blogs", []):
        if blog.get("field") != field["id"]:
            continue
        add(blog["platform"], blog["id"], "auto")

    # 3) 네이버 블로그 검색으로 새 후보 발굴 (여러 검색어에 반복 등장할수록 활동적)
    counts = {}
    for query in field["queries"]:
        pairs = naver_search(query)
        log("    · 검색 '%s' → 글 %d개" % (query, len(pairs)))
        for blog_id, _ in pairs:
            counts[blog_id] = counts.get(blog_id, 0) + 1
    for blog_id, _ in sorted(counts.items(), key=lambda kv: -kv[1])[:14]:
        if is_blocked_name(blog_id):
            continue
        add("네이버블로그", blog_id, "search")

    # 4) 티스토리 공식 검색으로 새 후보 발굴 (좋아요가 많은 글을 쓴 블로그 우선)
    tisto = {}
    for query in field["queries"]:
        found = tistory_search_posts(query)
        log("    · 티스토리 검색 '%s' → 블로그 %d곳" % (query, len({f[0] for f in found})))
        for ident, likes in found:
            tisto[ident] = tisto.get(ident, 0) + likes
    for ident, likes in sorted(tisto.items(), key=lambda kv: -kv[1])[:14]:
        add("티스토리", ident, "search", likes)

    return candidates[:MAX_CANDIDATES_PER_FIELD]


def collect_field(field, registry, budget_deadline):
    log("\n[%s] %s" % (field["emoji"], field["label"]))
    candidates = collect_candidates(field, registry)
    log("  후보 블로그 %d개 확인" % len(candidates))

    evaluated = []

    def check(cand):
        feed = load_blog_feed(cand["platform"], cand["id"])
        return evaluate_blog(field, cand["platform"], cand["id"], feed,
                             cand["origin"], cand.get("likes", 0))

    with ThreadPoolExecutor(max_workers=4) as pool:
        for result in pool.map(check, candidates):
            if result:
                evaluated.append(result)
    if time.time() > budget_deadline:
        log("  ! 시간 예산 초과 — 다음 단계부터 줄여서 진행")

    evaluated.sort(key=lambda b: -b["score"])

    # 플랫폼이 한쪽으로 몰리지 않게 상위권 안에서 티스토리/구글블로거를 끼워 넣는다
    chosen = evaluated[:MAX_BLOGS_PER_FIELD]
    if evaluated:
        platforms = {b["platform"] for b in chosen}
        for other in ("티스토리", "구글블로거"):
            if other in platforms:
                continue
            extra = next((b for b in evaluated if b["platform"] == other), None)
            if extra:
                chosen = chosen[:MAX_BLOGS_PER_FIELD - 1] + [extra]

    posts = []
    bloggers = []
    for blog in chosen:
        if time.time() > budget_deadline:
            log("  ! 시간 예산 초과 — 글 수집 중단")
            break
        picked = []
        for dt, item in blog["_items"]:
            if len(picked) >= MAX_POSTS_PER_BLOG:
                break
            if (datetime.now(KST) - dt).days > 400:
                continue
            title = item.get("title", "")
            tags = " ".join(item.get("tags", []))
            if field_match_score(title + " " + tags, field) == 0:
                continue
            picked.append((dt, item))
        for dt, item in picked:
            post = build_post(field, blog, item, blog["platform"])
            if post:
                posts.append(post)
        if picked:
            blog_posts = [p for p in posts if p["blogger_id"] == blog["id"]]
            if blog_posts:
                stats = blogger_summary(blog, blog_posts)
                bloggers.append(stats)

    # 글자 수 기준으로 지나치게 짧은 글(광고/공지)은 뒤로 밀되 버리지는 않는다
    posts.sort(key=lambda p: p["published_at"], reverse=True)
    log("  → 블로거 %d명 / 글 %d편" % (len(bloggers), len(posts)))
    for blog in bloggers:
        log("     - %-22s %-8s 글 %d편 평균 %5d자 (%s)" % (
            blog["name"][:22], blog["platform"], blog["post_count"],
            blog["avg_char_count"], blog["last_published_at"][:10]))
    return {"posts": posts, "bloggers": bloggers}


def blogger_summary(blog, posts):
    avg_char = int(sum(p["char_count"] for p in posts) / len(posts))
    avg_img = round(sum(p["image_count"] for p in posts) / len(posts), 1)
    avg_head = round(sum(p["heading_count"] for p in posts) / len(posts), 1)
    counter = {}
    for p in posts:
        for k in p["keywords"]:
            counter[k] = counter.get(k, 0) + 1
    top_keywords = [k for k, _ in sorted(counter.items(), key=lambda kv: -kv[1])[:6]]
    last = max((p["published_at"] for p in posts), default="")
    return {
        "id": blog["id"],
        "name": blog["name"],
        "platform": blog["platform"],
        "url": blog["url"],
        "rss_url": blog["rss_url"],
        "field": blog["field"],
        "post_count": len(posts),
        "avg_char_count": avg_char,
        "avg_image_count": avg_img,
        "avg_heading_count": avg_head,
        "top_keywords": top_keywords,
        "last_published_at": last,
        "activity_score": blog["score"],
        "recent_post_count": blog["recent_post_count"],
    }


# ---------------------------------------------------------------------------
# 분야 인사이트
# ---------------------------------------------------------------------------

PATTERN_ORDER = ["숫자·리스트형", "정보·가이드형", "후기·경험형", "질문형", "비교·분석형"]


def build_insights(field_id, label, posts):
    if not posts:
        return None
    n = len(posts)
    avg_char = int(sum(p["char_count"] for p in posts) / n)
    chars = sorted(p["char_count"] for p in posts)
    median_char = chars[len(chars) // 2]
    avg_head = round(sum(p["heading_count"] for p in posts) / n, 1)
    avg_img = round(sum(p["image_count"] for p in posts) / n, 1)

    if field_id == "all":
        # 전체 보기는 분야별 단어 수를 단순 합산하면 글 수가 많은 분야가 독차지하므로
        # 글마다 뽑은 키워드를 같은 무게로 센다
        counter = {}
        for p in posts:
            for k in p["keywords"]:
                counter[k] = counter.get(k, 0) + 1
    else:
        counter = dict(FIELD_WORDS.get(field_id, {}))
        if len(counter) < 20:
            for p in posts:
                for k in p["keywords"]:
                    counter[k] = counter.get(k, 0) + 1
    top_keywords = [{"word": k, "count": c} for k, c in
                    sorted(counter.items(), key=lambda kv: -kv[1])[:14]]

    patterns = {}
    examples = {}
    for p in posts:
        name = p["title_pattern"]
        patterns[name] = patterns.get(name, 0) + 1
        examples.setdefault(name, [])
        if len(examples[name]) < 3:
            examples[name].append(p["title"])
    pattern_stats = []
    for name in PATTERN_ORDER:
        if name in patterns:
            pattern_stats.append({
                "pattern": name,
                "count": patterns[name],
                "ratio": round(patterns[name] * 100.0 / n, 1),
                "examples": examples[name],
            })
    for name, count in patterns.items():
        if name not in PATTERN_ORDER:
            pattern_stats.append({"pattern": name, "count": count,
                                  "ratio": round(count * 100.0 / n, 1),
                                  "examples": examples.get(name, [])})
    pattern_stats.sort(key=lambda x: -x["count"])

    platform_counter = {}
    for p in posts:
        platform_counter[p["platform"]] = platform_counter.get(p["platform"], 0) + 1

    # 글 발행 간격 (블로거별 최신 글 기준)
    tips = []
    top = pattern_stats[0] if pattern_stats else None
    tips.append("이 분야 상위 블로거의 글은 평균 %s자(중간값 %s자)입니다. %s~%s자 사이를 목표로 잡으면 무난합니다."
                % (f"{avg_char:,}", f"{median_char:,}",
                   f"{max(600, median_char // 100 * 100 // 2):,}",
                   f"{max(1200, median_char // 100 * 100):,}"))
    if top:
        tips.append("제목은 ‘%s’ 형식이 %s%%로 가장 많습니다. 예: %s"
                    % (top["pattern"], ("%.0f" % top["ratio"]),
                       top["examples"][0] if top["examples"] else ""))
    if top_keywords:
        words = ", ".join(k["word"] for k in top_keywords[:4])
        tips.append("가장 자주 등장한 키워드는 %s입니다. 제목·첫 문단·소제목에 이 키워드를 자연스럽게 넣어 보세요." % words)
    tips.append("평균 소제목 %s개, 이미지 %s장을 씁니다. 소제목으로 3~5구간을 나누고 구간마다 이미지나 표를 1개씩 넣는 구성이 잘 읽힙니다."
                % (("%.1f" % avg_head), ("%.1f" % avg_img)))
    longest = max(posts, key=lambda p: p["char_count"])
    tips.append("이 분야에서 가장 길게 쓴 글은 %s님의 ‘%s’ (%s자)입니다. 긴 글은 소제목과 이미지로 호흡을 끊어 주는 것이 공통점입니다."
                % (longest["blogger_name"], longest["title"][:40], f'{longest["char_count"]:,}'))

    return {
        "field": field_id,
        "label": label,
        "post_count": n,
        "blogger_count": len({p["blogger_id"] for p in posts}),
        "avg_char_count": avg_char,
        "median_char_count": median_char,
        "avg_heading_count": avg_head,
        "avg_image_count": avg_img,
        "top_keywords": top_keywords,
        "title_pattern_stats": pattern_stats,
        "platform_stats": platform_counter,
        "writing_tips": tips[:4],
        "top_posts": [p["id"] for p in sorted(posts, key=lambda p: -p["char_count"])[:3]],
    }


# ---------------------------------------------------------------------------
# 메인
# ---------------------------------------------------------------------------

def main():
    started = time.time()
    budget_deadline = started + float(os.environ.get("RADAR_TIME_BUDGET", "540"))
    only = os.environ.get("RADAR_FIELDS", "")
    fields = [f for f in FIELDS if not only or f["id"] in only.split(",")]

    os.makedirs(DATA_DIR, exist_ok=True)
    seeds_path = os.path.join(DATA_DIR, "seeds.json")
    with open(seeds_path, encoding="utf-8") as fp:
        seeds = json.load(fp)

    registry_path = os.path.join(DATA_DIR, "bloggers.json")
    registry = {"blogs": [], "seeds": {}}
    if os.path.exists(registry_path):
        try:
            with open(registry_path, encoding="utf-8") as fp:
                registry = json.load(fp)
        except json.JSONDecodeError:
            pass
    registry["seeds"] = {k: v for k, v in seeds.items() if not k.startswith("_")}

    all_posts = []
    all_bloggers = []
    insights = {}
    field_meta = []

    for field in fields:
        result = collect_field(field, registry, budget_deadline)
        all_posts.extend(result["posts"])
        all_bloggers.extend(result["bloggers"])
        ins = build_insights(field["id"], field["label"], result["posts"])
        if ins:
            insights[field["id"]] = ins
        field_meta.append({
            "id": field["id"],
            "emoji": field["emoji"],
            "label": field["label"],
            "blogger_count": len(result["bloggers"]),
            "post_count": len(result["posts"]),
        })
        # 발굴 결과 누적
        for blog in result["bloggers"]:
            entry = {"id": blog["id"], "platform": blog["platform"], "name": blog["name"],
                     "field": blog["field"], "url": blog["url"],
                     "last_seen": datetime.now(KST).date().isoformat()}
            registry["blogs"] = [b for b in registry["blogs"]
                                 if not (b["id"] == blog["id"] and b["field"] == blog["field"])]
            registry["blogs"].append(entry)

    # 이전 실행 결과와 합치기 (분야별로 나눠 돌릴 때 사용)
    merge_path = os.path.join(DATA_DIR, "radar.json")
    if os.environ.get("RADAR_MERGE") and os.path.exists(merge_path):
        try:
            with open(merge_path, encoding="utf-8") as fp:
                previous = json.load(fp)
        except (json.JSONDecodeError, OSError):
            previous = None
        if previous:
            done = {f["id"] for f in field_meta}
            all_posts.extend([p for p in previous.get("posts", []) if p.get("field") not in done])
            all_bloggers.extend([b for b in previous.get("bloggers", []) if b.get("field") not in done])
            for field_id, ins in (previous.get("insights") or {}).items():
                if field_id not in done and field_id != "all":
                    insights.setdefault(field_id, ins)
            for f in previous.get("fields", []):
                if f["id"] not in done:
                    field_meta.append(f)
            order = {f["id"]: i for i, f in enumerate(FIELDS)}
            field_meta.sort(key=lambda f: order.get(f["id"], 99))

    merged = {}
    for field_id, counter in FIELD_WORDS.items():
        for word, count in counter.items():
            merged[word] = merged.get(word, 0) + count
    FIELD_WORDS["all"] = merged
    every = build_insights("all", "전체", all_posts)
    if every:
        insights["all"] = every

    now = datetime.now(KST)
    payload = {
        "generated_at": now.astimezone(timezone.utc).isoformat(),
        "generated_at_kst": now.strftime("%Y-%m-%d %H:%M"),
        "generated_date_kst": now.strftime("%Y-%m-%d"),
        "source": "네이버 블로그 검색·RSS, 티스토리 RSS, 구글 블로거 피드 (공개 글)",
        "fields": field_meta,
        "stats": {
            "total_posts": len(all_posts),
            "total_bloggers": len({(b["platform"], b["id"]) for b in all_bloggers}),
            "requests": STATS["requests"],
            "errors": STATS["errors"],
        },
        "posts": all_posts,
        "bloggers": all_bloggers,
        "insights": insights,
    }

    out_path = os.path.join(DATA_DIR, "radar.json")
    with open(out_path, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, indent=1)

    registry["updated_at"] = now.isoformat()
    registry["blogs"] = registry["blogs"][-400:]
    with open(registry_path, "w", encoding="utf-8") as fp:
        json.dump(registry, fp, ensure_ascii=False, indent=1)

    log("\n완료: 글 %d편 / 블로거 %d명 / 요청 %d회 / 오류 %d회 / %.1f초"
        % (len(all_posts), payload["stats"]["total_bloggers"],
           STATS["requests"], STATS["errors"], time.time() - started))
    log("저장: %s" % out_path)

    if len(all_posts) < MIN_POSTS_PER_FIELD * len(fields):
        log("! 수집량이 기대치보다 적습니다. 사이트 응답 상태를 확인하세요.")


if __name__ == "__main__":
    main()
