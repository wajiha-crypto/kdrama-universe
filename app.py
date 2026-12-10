# K-Drama Universe: "What should I watch tonight?"
# Run with:  python -m streamlit run app.py
import html
import itertools
import json
import re
import urllib.error
import urllib.request
from decimal import Decimal
from urllib.parse import quote_plus, urlencode

import altair as alt
import pandas as pd
import psycopg2
import streamlit as st

# ---- 1) database settings ----
# On your laptop: put DB_PASSWORD in the file  .streamlit/secrets.toml  (next to this app.py).
# Online (Streamlit Cloud): paste the same settings into the app's "Secrets" box.
# Never write a real password in this file, because this file goes to GitHub.
def setting(name, default):
    try:
        return st.secrets[name]
    except Exception:                    # no secrets file or no such key: use the default
        return default


DB_HOST = setting("DB_HOST", "localhost")
DB_PORT = int(setting("DB_PORT", 5432))
DB_NAME = setting("DB_NAME", "kdrama")
DB_USER = setting("DB_USER", "postgres")
DB_PASSWORD = setting("DB_PASSWORD", "YOUR_PASSWORD")
DB_SSLMODE = setting("DB_SSLMODE", "prefer")      # online databases need "require"
YOUTUBE_API_KEY = setting("YOUTUBE_API_KEY", "")   # optional: lets the app play trailers inside the page

# ---- app identity: change the name and the tagline here ----
APP_NAME = "KFlix"
APP_TAGLINE = "Tonight's drama, picked for you."


def make_icon(size=256):
    """Small logo: a pink-to-purple rounded square with a white play triangle (no font or file needed)."""
    from PIL import Image, ImageDraw
    big = size * 4                                              # draw large, then shrink for smooth edges
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    grad = Image.new("RGBA", (big, big))
    gp = grad.load()
    for y in range(big):
        for x in range(0, big, 4):
            t = (x + y) / (2 * big)                              # 0 at top-left, 1 at bottom-right
            c = (int(255 + (130 - 255) * t), int(95 + (95 - 95) * t), int(168 + (255 - 168) * t), 255)
            for dx in range(4):
                gp[x + dx, y] = c
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, big - 1, big - 1), radius=int(big * 0.24), fill=255)
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)
    d.polygon([(big * 0.38, big * 0.27), (big * 0.38, big * 0.73), (big * 0.74, big * 0.50)], fill=(255, 255, 255, 255))
    return img.resize((size, size), Image.LANCZOS)


# Logo files: put the folder "kflix_logo" (kflix_icon.png, kflix_logo_light.png, kflix_logo_dark.png) next to this file.
# If the folder is missing, the app falls back to the drawn icon above, so nothing breaks.
import os
LOGO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kflix_logo")


def logo_file(name):
    """Look for the logo file in kflix_logo/ next to this file, next to this file, or in the folder CMD was started in."""
    here = os.path.dirname(os.path.abspath(__file__))
    for folder in (LOGO_DIR, here, os.path.join(os.getcwd(), "kflix_logo"), os.getcwd()):
        path = os.path.join(folder, name)
        if os.path.exists(path):
            return path
    return None


try:
    _icon_file = logo_file("kflix_icon.png")
    if _icon_file:
        from PIL import Image as _PILImage
        APP_ICON = _PILImage.open(_icon_file)
    else:
        APP_ICON = make_icon()
except Exception:                                               # Pillow missing: the page just has no custom icon
    APP_ICON = None

st.set_page_config(page_title=f"{APP_NAME} | K-drama picks", page_icon=APP_ICON, layout="wide")


# ---------------------------------------------------------------------------
# Two sidebar switches: Language (English / Korean) and Theme (Light / Dark).
# Korean works like a dictionary: every English screen text is looked up in KO below.
# If a text is not in KO, it simply stays in English, so nothing can break.
# To translate one more text: add a line   "English text": "한국어",   to KO.
# ---------------------------------------------------------------------------
from streamlit.delta_generator import DeltaGenerator

KO = {
    # sidebar and navigation
    "Screens": "화면", "Discover": "탐색", "Mood quiz": "기분 퀴즈", "Find similar": "비슷한 드라마 찾기",
    "Taste Card": "취향 카드", "My list": "내 목록", "Trends": "트렌드", "Data stories": "데이터 이야기",
    "Connections": "연결 관계", "Ask the data": "데이터에 질문하기", "Database overview": "데이터베이스 개요",
    "Cursor ripple effect": "커서 물결 효과", "🌙 Dark mode": "🌙 다크 모드",
    "Tonight's drama, picked for you.": "오늘 밤의 드라마, 당신을 위해 골랐어요.",
    # general
    "▶ Trailer": "▶ 예고편", "Close": "닫기", "Start again": "다시 시작", "Cancel": "취소", "Remove": "삭제",
    "Watched": "시청 완료", "All": "전체", "(none)": "(선택 안 함)", "No rows found.": "결과가 없어요.",
    "To play trailers inside the app, add YOUTUBE_API_KEY to the secrets. Until then, use the YouTube link below.":
        "앱 안에서 예고편을 재생하려면 secrets에 YOUTUBE_API_KEY를 추가하세요. 그 전에는 아래 유튜브 링크를 이용하세요.",
    "Trailer: {title}{year}": "예고편: {title}{year}",
    "Leads: {x}": "주연: {x}",
    "Search result": "검색 결과", "Top drama": "최고의 드라마",
    "We could not find that drama": "해당 드라마를 찾을 수 없어요", "Try another one.": "다른 드라마를 골라 보세요.",
    # stats
    "Dramas": "드라마", "Average rating": "평균 평점", "Actors": "배우", "Years covered": "연도 범위",
    # discover
    "Tonight's top pick": "오늘 밤 최고의 추천작", "Show me another top pick": "다른 추천작 보기",
    "Picked for your mood": "기분에 맞춘 추천",
    "Search": "검색", "What is your mood?": "지금 기분은 어때요?", "**What is your mood?**": "**지금 기분은 어때요?**",
    "Or another genre": "다른 장르 고르기", "Who is watching?": "누가 보나요?",
    "New to K-drama (famous ones)": "K-드라마 입문 (유명작 위주)",
    "I watch a lot (hidden gems too)": "많이 봐요 (숨은 명작도 포함)",
    "Minimum rating": "최소 평점", "Surprise me": "놀라게 해줘요", "Tonight's surprise": "오늘 밤의 깜짝 추천",
    "Top picks for a {mood} mood": "{mood} 기분에 맞는 추천작", "More {mood} to explore": "더 많은 {mood} 작품",
    "Oh no, no {mood} drama matches these filters": "이런, 이 조건에 맞는 {mood} 드라마가 없어요",
    "Try a lower minimum rating or another mood.": "최소 평점을 낮추거나 다른 기분을 골라 보세요.",
    "Try lowering the minimum rating to {r}: {n} drama(s) would match.": "최소 평점을 {r}로 낮추면 {n}편이 나와요.",
    "Or choose 'I watch a lot' to include hidden gems: {n} drama(s) would match.":
        "또는 '많이 봐요'를 고르면 숨은 명작까지 {n}편이 나와요.",
    "Show me {g} picks": "{g} 추천작 보기",
    "Good morning": "좋은 아침이에요", "Good afternoon": "좋은 오후예요", "Good evening": "좋은 저녁이에요", "Late night?": "늦은 밤이네요?",
    "Start the day light. A comedy goes well with breakfast.": "가볍게 하루를 시작해요. 아침 식사엔 코미디가 어울려요.",
    "A slow afternoon is made for a sweet romance.": "느긋한 오후엔 달콤한 로맨스가 딱이에요.",
    "Settle in for a proper drama night.": "제대로 된 드라마의 밤을 즐겨 보세요.",
    "Try a thriller, if you are brave enough.": "용기가 있다면 스릴러를 도전해 보세요.",
    "Behind this screen: query Q7 (3_questions.sql), a 2-join query with EXISTS for the genre.":
        "이 화면의 쿼리: Q7 (3_questions.sql), 장르에 EXISTS를 쓴 2-join 쿼리.",
    "Dramas with {name}": "{name} 출연 드라마", "{n} drama(s) where {name} is a lead.": "{name}이(가) 주연인 드라마 {n}편.",
    "No dramas found for {name}": "{name}의 드라마를 찾을 수 없어요",
    "This actor has no lead role in the database yet.": "이 배우의 주연작이 아직 데이터베이스에 없어요.",
    "Top rated by the crowd": "관객 최고 평점", "Hidden gems": "숨은 명작", "Fan favourites": "팬들이 사랑한 작품",
    "Fresh and well rated": "신작 중 평점 높은 작품",
    "Finding your perfect drama...": "딱 맞는 드라마를 찾는 중...", "Dimming the lights...": "조명을 낮추는 중...",
    "Pouring the tea...": "차를 따르는 중...", "Searching for a plot twist...": "반전을 찾는 중...",
    "Grabbing the tissues...": "휴지를 챙기는 중...", "Loading...": "불러오는 중...",
    # mood quiz
    "Three quick questions and we pick one perfect drama for tonight.": "간단한 질문 세 개로 오늘 밤 딱 맞는 드라마를 골라 드려요.",
    "1. Tonight I want to...": "1. 오늘 밤 나는...", "2. How long a commitment?": "2. 얼마나 긴 드라마가 좋나요?",
    "2. A famous hit or a hidden gem?": "2. 유명 히트작 vs 숨은 명작?", "3. Old or new?": "3. 예전 작품 vs 최신 작품?",
    "Cry my eyes out": "펑펑 울고 싶어요", "Laugh out loud": "크게 웃고 싶어요",
    "Stay on the edge of my seat": "손에 땀을 쥐고 싶어요", "Escape to another world": "다른 세계로 떠나고 싶어요",
    "Short and sweet (up to 12 episodes)": "짧고 굵게 (12부작 이하)", "Standard (13 to 16 episodes)": "보통 (13~16부작)",
    "A long journey (17 episodes or more)": "긴 여정 (17부작 이상)",
    "A famous hit everyone talks about": "모두가 얘기하는 유명 히트작", "A hidden gem": "숨은 명작",
    "Something classic (before 2015)": "클래식 (2015년 이전)", "Something recent (2015 or later)": "최신작 (2015년 이후)",
    "I do not mind": "상관없어요", "{a} of 3 answered": "3개 중 {a}개 답변 완료",
    "Matching your mood...": "기분에 맞는 작품을 찾는 중...",
    "No drama matches this mood": "이 기분에 맞는 드라마가 없어요", "Try different answers.": "다른 답을 골라 보세요.",
    "Your perfect pick for tonight": "오늘 밤 딱 맞는 추천작", "Also great for tonight": "오늘 밤 함께 보면 좋은 작품",
    "You want to {m}, so we looked for {f} dramas. This one is rated {r} by {v} viewers.":
        "'{m}' 기분이라서 {f} 드라마를 찾았어요. 이 작품은 시청자 {v}명이 평점 {r}점을 줬어요.",
    "great": "멋진",
    "We ignored the old-or-new answer to find a match.": "맞는 작품을 찾기 위해 '예전/최신' 답은 무시했어요.",
    "We relaxed the length / fame answer to find a match.": "맞는 작품을 찾기 위해 '길이/유명도' 조건을 완화했어요.",
    "No drama matched all your answers, so we kept only your mood.": "모든 답에 맞는 드라마가 없어서 기분만 반영했어요.",
    # trends
    "Behind this screen: Q6 (yearly average) and Q8 (year x genre heatmap) in 3_questions.sql.":
        "이 화면의 쿼리: 3_questions.sql의 Q6(연도별 평균), Q8(연도 x 장르 히트맵).",
    "Years": "연도", "Minimum dramas behind each cell": "셀당 최소 드라마 수",
    "Average rating by year": "연도별 평균 평점", "Rating heatmap: year x genre": "평점 히트맵: 연도 x 장르",
    "Hover a point for that year's top drama. Click it to see the poster.": "점 위에 마우스를 올리면 그해 최고 드라마가 보이고, 클릭하면 포스터가 나와요.",
    "Hover a cell for its top drama. Click it to see the poster.": "칸 위에 마우스를 올리면 최고 드라마가 보이고, 클릭하면 포스터가 나와요.",
    "Explore every drama": "모든 드라마 둘러보기",
    "Each dot is one drama (bigger dot = more votes). Hover for its name, click it to see its poster.":
        "점 하나가 드라마 한 편이에요 (클수록 투표 수 많음). 올려 보면 이름, 클릭하면 포스터가 나와요.",
    "Best year in this range: {y} (average {a} over {n} dramas)": "이 범위에서 최고의 해: {y}년 (평균 {a}, 드라마 {n}편)",
    "Best cell: {g} dramas of {y} (average {a} over {n} dramas)": "최고의 칸: {y}년 {g} 드라마 (평균 {a}, 드라마 {n}편)",
    # connections
    "Six Degrees of K-Drama": "K-드라마 6단계 법칙",
    "Two actors are linked if they were the leads of the same drama. How many steps connect them?":
        "같은 드라마의 주연이면 두 배우는 연결돼요. 몇 단계로 이어질까요?",
    "From": "출발", "To": "도착", "Look up to this many steps": "최대 탐색 단계",
    "Choose two different actors.": "서로 다른 두 배우를 고르세요.",
    "No connection found within {n} steps. They may belong to separate groups of actors.":
        "{n}단계 안에서 연결을 찾지 못했어요. 서로 다른 배우 그룹일 수 있어요.",
    "Writer-actor network": "작가-배우 네트워크", "Start from": "시작점", "A writer": "작가", "An actor": "배우",
    "Writer": "작가", "Actor": "배우", "Six Degrees": "6단계",
    "Behind this screen: Q9 (Six Degrees, recursive WITH) and Q10 (writer-actor network).":
        "이 화면의 쿼리: Q9(6단계, 재귀 WITH), Q10(작가-배우 네트워크).",
    # find similar
    "Pick a drama you liked. We suggest dramas with the same writer, the same lead actor or the same genres, and tell you why.":
        "좋아한 드라마를 고르세요. 같은 작가, 같은 주연 배우, 같은 장르의 드라마를 이유와 함께 추천해요.",
    "Type or pick a drama": "드라마를 입력하거나 선택하세요", "Suggest only dramas rated at least": "이 평점 이상만 추천",
    "...with at least this many votes": "...최소 투표 수", "You may also like": "이런 작품도 좋아할 거예요",
    # taste card
    "Your K-drama Taste Card": "나의 K-드라마 취향 카드", "Your K-drama DNA": "나의 K-드라마 DNA",
    "Pick three dramas you love, or use your favourites. We turn them into your K-drama DNA.":
        "좋아하는 드라마 세 편을 고르거나 즐겨찾기를 사용하세요. 당신의 K-드라마 DNA로 바꿔 드려요.",
    "Build my card from": "카드 만들 재료", "Three dramas I pick": "내가 고른 드라마 세 편", "My favourites": "내 즐겨찾기",
    "Your 3 favourite dramas": "좋아하는 드라마 3편", "Favourite writer": "좋아하는 작가", "Favourite lead": "좋아하는 주연",
    "Share your card": "카드 공유하기",
    "Save your card as a picture (1080 x 1920, story size) and send it to a friend.":
        "카드를 사진(1080 x 1920, 스토리 크기)으로 저장해서 친구에게 보내 보세요.",
    "Not enough favourites yet": "아직 즐겨찾기가 부족해요",
    "You have {n}. Save at least 3 dramas with the heart button, then come back.":
        "현재 {n}편이에요. 하트 버튼으로 3편 이상 저장한 뒤 다시 오세요.",
    "Using your {n} most recent favourites.": "최근 즐겨찾기 {n}편을 사용해요.",
    # data stories
    "Four questions, answered from the database (queries Q12 to Q15 in 3_questions.sql).":
        "데이터베이스로 답하는 네 가지 질문 (3_questions.sql의 Q12~Q15).",
    "1. Does fame change the rating?": "1. 유명세가 평점을 바꿀까?",
    "2. Does a writer's second drama do worse than the first?": "2. 작가의 두 번째 드라마는 첫 번째보다 못할까?",
    "3. Hidden gems": "3. 숨은 명작", "4. Guilty pleasures": "4. 알면서도 빠지는 작품",
    "Biggest drops:": "가장 크게 떨어진 경우:",
    "Rated 8.5 or more, with 100 to 1,999 votes.": "평점 8.5 이상, 투표 수 100~1,999.",
    "Watched by 50,000 or more people, but rated below 7.": "5만 명 이상이 봤지만 평점 7 미만.",
    "Correlation between rating and log(votes): {r}. Closer to 1 means more famous dramas tend to be rated higher.":
        "평점과 log(투표 수)의 상관계수: {r}. 1에 가까울수록 유명한 드라마가 더 높은 평점을 받는 경향이 있어요.",
    "Writers with at least two rated dramas: {n}. Average change from first to second: {c} rating points. Second drama rated lower for {p}% of writers.":
        "평점이 있는 드라마가 2편 이상인 작가: {n}명. 첫 작품에서 두 번째로의 평균 변화: {c}점. 작가의 {p}%가 두 번째 작품 평점이 더 낮았어요.",
    # my list
    "Only a username is stored (no personal data). Save dramas, rate the ones you watched, and get suggestions based on what you liked.":
        "사용자 이름만 저장돼요 (개인정보 없음). 드라마를 저장하고, 본 작품에 평점을 매기고, 취향 기반 추천을 받아 보세요.",
    "Your username": "사용자 이름", "Sign in / create": "로그인 / 만들기", "Type a username first.": "먼저 사용자 이름을 입력하세요.",
    "Sign in with any username to start your list.": "아무 사용자 이름으로 로그인해서 목록을 시작하세요.",
    "Signed in as {u}": "{u}(으)로 로그인됨",
    "Watchlist": "볼 목록", "Watched and my ratings": "시청 완료와 내 평점", "Recommended for you": "맞춤 추천", "Favourites": "즐겨찾기",
    "Add a drama to your watchlist": "볼 목록에 드라마 추가", "Add to watchlist": "볼 목록에 추가",
    "Ten dramas on your list. Time to press play!": "목록에 드라마가 10편이에요. 이제 재생 버튼을 누를 시간!",
    "Marked as watched: {t}": "시청 완료로 표시: {t}", "Your watchlist is empty": "볼 목록이 비어 있어요",
    "Add a drama above to start your list.": "위에서 드라마를 추가해 목록을 시작하세요.",
    "**How was {t}?**": "**{t} 어땠나요?**", "Save and mark as watched": "저장하고 시청 완료로 표시",
    "Added {d}": "추가일 {d}", "A drama you watched": "본 드라마", "Your rating": "내 평점", "Save my rating": "내 평점 저장",
    "Suggest only dramas rated at least (IMDb)": "이 IMDb 평점 이상만 추천", "IMDb {r} | {v} votes": "IMDb {r} | 투표 {v}표",
    "The favourite table could not be created. Ask the database owner to allow CREATE TABLE.":
        "즐겨찾기 테이블을 만들 수 없어요. 데이터베이스 관리자에게 CREATE TABLE 권한을 요청하세요.",
    "Add a drama to your favourites": "즐겨찾기에 드라마 추가", "Add to favourites": "즐겨찾기에 추가",
    "{n} favourite(s). Open the Taste Card screen and choose 'My favourites' to turn them into a shareable picture.":
        "즐겨찾기 {n}편. 취향 카드 화면에서 '내 즐겨찾기'를 고르면 공유용 사진으로 만들 수 있어요.",
    "♡ Save": "♡ 저장", "♥ Saved": "♥ 저장됨",
    # ask the data
    "Pick a question and fill in the blanks. You get the answer and the SQL behind it.":
        "질문을 고르고 빈칸을 채우세요. 답과 그 뒤의 SQL을 보여 드려요.",
    "Question": "질문", "Genre": "장르", "Started in or after": "이 연도 이후 시작", "Minimum votes": "최소 투표 수",
    "Writer (type to search)": "작가 (입력해서 검색)", "At least this many rated dramas": "평점 있는 드라마 최소 편수",
    "Actor (type to search)": "배우 (입력해서 검색)", "SQL used": "사용된 SQL",
    "Best dramas of a genre": "장르별 최고 드라마", "Dramas of a writer": "작가의 드라마",
    "Best writers by average rating": "평균 평점 높은 작가", "Dramas of an actor (as a lead)": "배우의 드라마 (주연)",
    "Who worked with this actor?": "이 배우와 함께 일한 사람은?", "Directors with the most dramas": "드라마가 가장 많은 감독",
    "Average rating of each genre": "장르별 평균 평점",
    # database overview
    "The database behind the app, read live from PostgreSQL: table sizes, missing values, rules, indexes and a speed test.":
        "앱 뒤의 데이터베이스를 PostgreSQL에서 실시간으로 읽어요: 테이블 크기, 결측값, 규칙, 인덱스, 속도 테스트.",
    "Tables and NULLs": "테이블과 NULL", "Rules": "규칙", "Indexes and speed": "인덱스와 속도", "Cleaning log": "정제 기록",
    "Total rows in the 9 tables": "9개 테이블의 전체 행 수", "Look inside a table": "테이블 들여다보기", "Table": "테이블",
    "Primary keys": "기본 키", "Foreign keys": "외래 키", "CHECK rules": "CHECK 규칙", "UNIQUE rules": "UNIQUE 규칙",
    "Show": "보기", "Indexes": "인덱스", "Speed test (EXPLAIN ANALYZE)": "속도 테스트 (EXPLAIN ANALYZE)",
    "Query to test": "테스트할 쿼리", "Run speed test": "속도 테스트 실행",
    "**Normal (PostgreSQL chooses)**": "**일반 (PostgreSQL이 선택)**", "**Index scans switched off**": "**인덱스 스캔 끔**",
    "{t}: {n} rows. NULL means the value is missing.": "{t}: {n}행. NULL은 값이 없다는 뜻이에요.",
    "Primary key = every row is unique. Foreign key = a link must point to a row that exists. CHECK = a value must pass a test (for example a rating between 0 and 10).":
        "기본 키 = 모든 행이 고유함. 외래 키 = 연결은 실제 존재하는 행을 가리켜야 함. CHECK = 값이 조건을 통과해야 함 (예: 평점 0~10).",
    "Includes the automatic indexes that PostgreSQL makes for every primary key and UNIQUE rule.":
        "모든 기본 키와 UNIQUE 규칙에 대해 PostgreSQL이 자동으로 만드는 인덱스를 포함해요.",
    # genres
    "Romance": "로맨스", "Comedy": "코미디", "Drama": "드라마", "Thriller": "스릴러", "Melodrama": "멜로",
    "Youth": "청춘", "Family": "가족", "Mystery": "미스터리", "Crime": "범죄", "Horror": "공포",
    "Fantasy": "판타지", "Sci-Fi": "SF", "Action": "액션", "History": "사극", "Medical": "의학", "Music": "음악",
    "Sport": "스포츠", "Political": "정치", "Business": "비즈니스", "War": "전쟁", "Adventure": "모험",
    "Animation": "애니메이션", "Documentary": "다큐멘터리", "Reality": "리얼리티", "Musical": "뮤지컬",
    "Food": "음식", "Law": "법정", "Supernatural": "초자연", "Biography": "전기", "Western": "서부극",
}


KO.update({
    "Hover stories are off: the drama table has no story column (synopsis, description, overview or plot).":
        "마우스를 올렸을 때 줄거리가 보이지 않아요: drama 테이블에 줄거리 컬럼(synopsis, description, overview, plot)이 없어요.",
    "KOREAN DRAMA UNIVERSE": "한국 드라마 유니버스", "Korean Drama Universe": "한국 드라마 유니버스",
    "Start exploring": "둘러보기 시작",
    "Pick a mood, take a quiz, explore actors and keep your own list. Every answer comes straight from a PostgreSQL database.":
        "기분을 고르고, 퀴즈를 풀고, 배우를 살펴보고, 나만의 목록을 만들어 보세요. 모든 답은 PostgreSQL 데이터베이스에서 바로 가져와요.",
    "Behind the scenes": "비하인드 더 신",
    "Actors": "배우", "About": "소개", "🎨 Mood colours": "🎨 기분별 색상",
    "Top 10 on KFlix": "KFlix 인기 TOP 10", "Because you liked {t}": "{t}을(를) 좋아하셨다면",
    "Choose an actor (type to search)": "배우 선택 (입력해서 검색)",
    "Pick an actor to see their dramas, favourite genres and most frequent co-stars.":
        "배우를 고르면 출연 드라마, 자주 나온 장르, 가장 많이 함께한 배우를 보여 드려요.",
    "lead dramas": "주연 드라마", "average rating": "평균 평점", "Best": "최고작",
    "The database has no actor photos, so the circle shows initials.": "데이터베이스에 배우 사진이 없어서 원 안에 이니셜을 보여 줘요.",
    "Most frequent co-stars": "가장 많이 함께한 배우", "No actors found": "배우를 찾을 수 없어요",
    "The actor table is empty.": "배우 테이블이 비어 있어요.",
    "Behind this screen: three queries on drama_lead (dramas, co-stars via a self-join, favourite genres).":
        "이 화면의 쿼리: drama_lead에 대한 세 개의 쿼리 (드라마, 셀프 조인으로 공동 출연자, 선호 장르).",
    "Badges": "배지", "Badges could not be loaded right now.": "지금은 배지를 불러올 수 없어요.",
    "You earned {n} of {m} badges": "배지 {m}개 중 {n}개를 획득했어요",
    "First Episode": "첫 번째 에피소드", "Mark your first drama as watched": "첫 드라마를 시청 완료로 표시하세요",
    "Binge Starter": "정주행 입문자", "Watch 5 dramas": "드라마 5편 시청",
    "Drama Addict": "드라마 중독자", "Watch 15 dramas": "드라마 15편 시청",
    "Collector": "수집가", "Save 5 favourites": "즐겨찾기 5개 저장",
    "Planner": "계획왕", "Put 10 dramas on your watchlist": "볼 목록에 드라마 10편 담기",
    "Hidden Gem Hunter": "숨은 명작 사냥꾼", "Watch 3 hidden gems": "숨은 명작 3편 시청",
    "Genre Lover": "장르 애호가", "{g} Lover": "{g} 애호가", "Watch or save 3 dramas of one genre": "한 장르의 드라마 3편 시청 또는 저장",
    "Honest Critic": "솔직한 평론가", "Give a drama 5 or less": "드라마에 5점 이하 주기",
    "**KFlix** is a Korean drama discovery app built on a PostgreSQL database. Pick a mood, take a quiz, explore actors, keep your own list and see what the data says about K-drama.":
        "**KFlix**는 PostgreSQL 데이터베이스로 만든 한국 드라마 탐색 앱이에요. 기분을 고르고, 퀴즈를 풀고, 배우를 살펴보고, 나만의 목록을 만들고, 데이터가 말하는 K-드라마를 확인해 보세요.",
    "What you can do": "이런 걸 할 수 있어요", "How it works": "작동 방식", "Built with": "사용한 기술",
    "Pick a mood and get top picks, a Top 10 row and shelves of hidden gems.": "기분을 고르면 추천작, TOP 10, 숨은 명작 목록을 보여 줘요.",
    "Three quick questions and one perfect drama for tonight.": "간단한 질문 세 개로 오늘 밤 딱 맞는 드라마를 골라 줘요.",
    "Choose a drama you liked and see why we suggest others.": "좋아한 드라마를 고르면 다른 작품을 추천하는 이유까지 보여 줘요.",
    "An actor's dramas, favourite genres and most frequent co-stars.": "배우의 드라마, 선호 장르, 가장 자주 함께한 배우.",
    "Turn three favourite dramas into a shareable picture.": "좋아하는 드라마 세 편을 공유용 사진으로 만들어요.",
    "Watchlist, your own ratings, favourites, recommendations and badges.": "볼 목록, 내 평점, 즐겨찾기, 추천, 배지.",
    "Rating trends and a year x genre heatmap.": "평점 추세와 연도 x 장르 히트맵.",
    "Four questions answered with SQL.": "SQL로 답하는 네 가지 질문.",
    "Six degrees between actors and a writer-actor network.": "배우 사이의 6단계와 작가-배우 네트워크.",
    "Pick a question and see the answer with its SQL.": "질문을 고르면 답과 SQL을 함께 보여 줘요.",
    "Tables, rules, indexes and a live speed test.": "테이블, 규칙, 인덱스, 실시간 속도 테스트.",
    "**1. Data**  \nDramas, writers, directors, actors and genres, cleaned and loaded into PostgreSQL.":
        "**1. 데이터**  \n드라마, 작가, 감독, 배우, 장르를 정제해서 PostgreSQL에 넣었어요.",
    "**2. Database**  \nNine linked tables with primary keys, foreign keys, CHECK rules and indexes.":
        "**2. 데이터베이스**  \n기본 키, 외래 키, CHECK 규칙, 인덱스가 있는 9개의 연결된 테이블.",
    "**3. App**  \nEvery screen runs SQL queries (joins, EXISTS, recursive WITH) and shows the result with Streamlit.":
        "**3. 앱**  \n모든 화면이 SQL 쿼리(조인, EXISTS, 재귀 WITH)를 실행하고 Streamlit으로 결과를 보여 줘요.",
})


def is_ko():
    return st.session_state.get("kd_lang", "English") == "한국어"


def is_dark():
    return bool(st.session_state.get("kd_dark", False))


def t(text):
    """Screen text in the chosen language (English stays as it is)."""
    if isinstance(text, str) and is_ko():
        return KO.get(text, text)
    return text


def tf(template, **kw):
    """Translate a text with {blanks}, then fill the blanks."""
    return t(template).format(**kw)


def gn(name):
    """Genre or mood word inside a sentence: Korean word, or lower-case English."""
    return t(name) if is_ko() else str(name).lower()


_TEXT_FUNCS = ["title", "header", "subheader", "caption", "markdown", "write", "info", "warning", "success",
               "error", "button", "toggle", "text_input", "text_area", "expander", "metric", "link_button",
               "slider", "selectbox", "radio", "multiselect", "select_slider", "pills", "number_input", "checkbox"]
_OPTION_FUNCS = {"selectbox", "radio", "multiselect", "select_slider", "pills"}


def _show(option):
    return t(option) if isinstance(option, str) else str(option)


def _translate_call(name, args, kwargs):
    args = list(args)
    if args and isinstance(args[0], str):
        args[0] = t(args[0])
    elif args and name == "tabs" and isinstance(args[0], (list, tuple)):
        args[0] = [t(x) for x in args[0]]
    if isinstance(kwargs.get("label"), str):
        kwargs["label"] = t(kwargs["label"])
    if name in _OPTION_FUNCS and "format_func" not in kwargs:
        kwargs["format_func"] = _show
    return args, kwargs


def _wrap_method(name, fn):
    def inner(self, *args, **kwargs):
        if is_ko():
            args, kwargs = _translate_call(name, args, kwargs)
        return fn(self, *args, **kwargs)
    inner.__name__ = getattr(fn, "__name__", name)
    inner._kd_wrapped = True
    return inner


def _wrap_func(name, fn):
    def inner(*args, **kwargs):
        if is_ko():
            args, kwargs = _translate_call(name, args, kwargs)
        return fn(*args, **kwargs)
    inner.__name__ = getattr(fn, "__name__", name)
    inner._kd_wrapped = True
    return inner


def install_translation():
    """Wrap Streamlit's text and widget functions once (a script rerun must not wrap them again)."""
    for name in _TEXT_FUNCS + ["tabs"]:
        cls_fn = getattr(DeltaGenerator, name, None)
        if cls_fn is not None and not getattr(cls_fn, "_kd_wrapped", False):
            setattr(DeltaGenerator, name, _wrap_method(name, cls_fn))
        mod_fn = getattr(st, name, None)
        if mod_fn is not None and not getattr(mod_fn, "_kd_wrapped", False):
            setattr(st, name, _wrap_func(name, mod_fn))


install_translation()


def force_theme_css(dark):
    """Colours for Streamlit's own widgets, so the app's Light/Dark switch works whatever the Streamlit theme is."""
    fg, soft = ("#f3ecff", "rgba(243,236,255,.68)") if dark else ("#2b2438", "rgba(43,36,56,.68)")
    field = "rgba(255,255,255,.08)" if dark else "rgba(255,255,255,.80)"
    line = "rgba(255,255,255,.20)" if dark else "rgba(120,100,150,.35)"
    pop = "#241540" if dark else "#ffffff"
    hover = "rgba(255,111,181,.22)" if dark else "rgba(255,111,181,.14)"
    code = "rgba(0,0,0,.38)" if dark else "rgba(120,100,150,.10)"
    return f"""<style>
:root {{ color-scheme: {'dark' if dark else 'light'}; }}
.stApp, [data-testid="stAppViewContainer"], [data-testid="stSidebar"], [data-testid="stHeader"],
[data-testid="stMarkdownContainer"], [data-testid="stWidgetLabel"], [data-testid="stMetricLabel"],
[data-testid="stMetricValue"], [data-testid="stExpander"] summary, [data-testid="stRadio"] label,
[data-testid="stCheckbox"] label, [data-testid="stToggle"] label {{ color: {fg} !important; }}
[data-testid="stMarkdownContainer"] p, [data-testid="stMarkdownContainer"] li {{ color: inherit !important; }}
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {{ color: {soft} !important; }}
[data-testid="stHeader"] * {{ color: {fg}; }}
.stApp h2, .stApp h3, .stApp h4 {{ color: {fg} !important; }}
.stButton > button, [data-testid="stLinkButton"] a {{ color: {fg} !important; }}
.stButton > button, [data-testid="stBaseButton-secondary"], [data-testid="stLinkButton"] a {{ background-color: transparent !important; }}
button[role="tab"] {{ color: {soft} !important; }}
button[role="tab"][aria-selected="true"] {{ color: var(--kd-text, #ff4f9e) !important; }}
[data-testid="stHeader"] {{ background: transparent !important; }}
/* the box around every kind of field (newer Streamlit first, then the older baseweb names) */
[data-testid="stTextInputRootElement"], [data-testid="stTextAreaRootElement"], [data-testid="stNumberInputContainer"],
[data-testid="stSelectbox"] [role="group"], [data-testid="stMultiSelect"] [role="group"],
[data-baseweb="input"] > div, [data-baseweb="select"] > div, [data-baseweb="textarea"] {{
    background: {field} !important; border: 1px solid {line} !important; }}
textarea, input[type="text"], input[type="number"], input[type="password"], input[role="combobox"] {{
    background: transparent !important; color: {fg} !important; -webkit-text-fill-color: {fg} !important; caret-color: {fg}; }}
input::placeholder, textarea::placeholder {{ color: {soft} !important; -webkit-text-fill-color: {soft} !important; opacity: 1; }}
[data-testid="stSelectboxVirtualDropdown"], [data-testid="stSelectboxVirtualDropdown"] ul {{ background: {pop} !important; color: {fg} !important; }}
[data-baseweb="tag"], [data-testid="stMultiSelect"] span[data-baseweb="tag"] {{
    background: linear-gradient(90deg, var(--kd-ba, #ff5fa8), var(--kd-bb, #9b6bff)) !important; color: var(--kd-on, #fff) !important; }}
[data-baseweb="tag"] * {{ color: var(--kd-on, #fff) !important; }}
/* mood chips (st.pills) and segmented controls */
[data-testid="stButtonGroup"] button, [data-testid^="stBaseButton-pills"], [data-testid^="stBaseButton-segmented"] {{
    background: {field} !important; color: {fg} !important; border: 1px solid {line} !important; }}
[data-testid="stButtonGroup"] button * {{ color: inherit !important; }}
[data-testid="stButtonGroup"] button:hover {{ background: {hover} !important; }}
[data-testid="stButtonGroup"] button[aria-checked="true"], [data-testid="stBaseButton-pillsActive"],
[data-testid="stBaseButton-segmented_controlActive"] {{
    background: linear-gradient(90deg, var(--kd-ba, #ff5fa8), var(--kd-bb, #9b6bff)) !important;
    color: var(--kd-on, #fff) !important; border-color: transparent !important; font-weight: 700; }}
[data-baseweb="select"] svg, [data-baseweb="select"] span {{ color: {fg} !important; fill: {fg} !important; }}
[data-baseweb="popover"] > div, [data-baseweb="menu"], ul[role="listbox"] {{ background: {pop} !important; color: {fg} !important; }}
[data-baseweb="menu"] li, [role="option"] {{ background: transparent !important; color: {fg} !important; }}
[data-baseweb="menu"] li:hover, [role="option"]:hover, [role="option"][aria-selected="true"] {{ background: {hover} !important; }}
[data-testid="stSlider"] [data-testid="stTickBarMin"], [data-testid="stSlider"] [data-testid="stTickBarMax"],
[data-testid="stSlider"] [data-testid="stThumbValue"] {{ color: {fg} !important; }}
[data-testid="stExpander"] details {{ border-color: {line} !important; }}
[data-testid="stAlert"] * {{ color: {fg} !important; }}
[data-testid="stCode"], [data-testid="stCode"] pre, [data-testid="stCode"] code, pre {{ background: {code} !important; color: {fg} !important; }}
</style>"""


# ---------------------------------------------------------------------------
# Look and feel: soft K-drama night colours, glass panels, hover effects and a
# soft pink ripples that appear under the cursor when the mouse moves (switch in the sidebar).
# The background follows the real Streamlit theme (light or dark) so the words are always readable.
# Only appearance: nothing here touches the database or the queries.
# ---------------------------------------------------------------------------
THEME_CSS = r"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600&family=Gowun+Batang:wght@400;700&display=swap');

/* ---------- background: light and dark versions (chosen by the real Streamlit theme, see the script below) ---------- */
.stApp {
    font-family: 'Poppins', 'Segoe UI', sans-serif;
    background-attachment: fixed;
    background:
        radial-gradient(900px 520px at 8% -8%,  rgba(255, 150, 200, .45), transparent 60%),
        radial-gradient(800px 560px at 100% 6%, rgba(180, 160, 255, .42), transparent 58%),
        radial-gradient(900px 600px at 50% 115%, rgba(255, 190, 150, .38), transparent 60%),
        linear-gradient(160deg, #fff6fa 0%, #f6f1ff 50%, #fff8f2 100%);
}
html[data-kd="dark"] .stApp {
    background:
        radial-gradient(1000px 560px at 8% -8%,  rgba(255, 105, 180, .24), transparent 60%),
        radial-gradient(900px 600px at 100% 6%,  rgba(138, 99, 255, .28), transparent 58%),
        radial-gradient(900px 620px at 50% 118%, rgba(255, 160, 120, .16), transparent 60%),
        linear-gradient(160deg, #150b26 0%, #1c1034 48%, #0f0a1d 100%);
    background-attachment: fixed;
}
[data-testid="stHeader"] { background: transparent; }

/* ---------- title and headings ---------- */
.stApp h1 {
    font-family: 'Gowun Batang', Georgia, serif !important;
    font-weight: 700;
    letter-spacing: .3px;
    background: linear-gradient(90deg, #ff5fa8, #9b6bff 55%, #ff9a56);
    -webkit-background-clip: text;
    background-clip: text;
    -webkit-text-fill-color: transparent;
}
.stApp h2, .stApp h3 {
    font-family: 'Gowun Batang', Georgia, serif !important;
}
.stApp h2 {
    border-left: 4px solid #ff6fb5;
    padding-left: .65rem;
}

/* ---------- sidebar as a frosted-glass panel ---------- */
[data-testid="stSidebar"] {
    background: rgba(255, 255, 255, .55) !important;
    backdrop-filter: blur(16px);
    -webkit-backdrop-filter: blur(16px);
    border-right: 1px solid rgba(255, 111, 181, .25);
}
html[data-kd="dark"] [data-testid="stSidebar"] {
    background: rgba(22, 12, 40, .62) !important;
    border-right: 1px solid rgba(255, 255, 255, .08);
}
[data-testid="stSidebar"] label { transition: transform .15s ease; }
[data-testid="stSidebar"] label:hover { transform: translateX(4px); }

/* ---------- posters: rounded, lift and glow on hover ---------- */
[data-testid="stImage"] img {
    border-radius: 14px;
    transition: transform .25s ease, box-shadow .25s ease;
}
[data-testid="stImage"] img:hover {
    transform: translateY(-6px) scale(1.035);
    box-shadow: 0 16px 34px rgba(255, 105, 180, .38);
}

/* ---------- buttons ---------- */
.stButton > button, [data-testid="stLinkButton"] a {
    border-radius: 999px;
    border: 1px solid rgba(255, 111, 181, .55);
    background: linear-gradient(135deg, rgba(255, 111, 181, .16), rgba(138, 99, 255, .16));
    transition: transform .18s ease, box-shadow .18s ease, border-color .18s ease;
}
.stButton > button:hover, [data-testid="stLinkButton"] a:hover {
    transform: translateY(-2px);
    border-color: #ff6fb5;
    box-shadow: 0 8px 22px rgba(255, 111, 181, .38);
}

/* ---------- small glass cards ---------- */
[data-testid="stMetric"] {
    background: rgba(255, 255, 255, .45);
    border: 1px solid rgba(255, 111, 181, .25);
    border-radius: 16px;
    padding: 12px 16px;
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
}
html[data-kd="dark"] [data-testid="stMetric"] {
    background: rgba(255, 255, 255, .06);
    border: 1px solid rgba(255, 255, 255, .10);
}
[data-testid="stDataFrame"] { border-radius: 12px; overflow: hidden; }
[data-testid="stExpander"] { border-radius: 14px; }
button[role="tab"][aria-selected="true"] { color: #ff4f9e; }

/* ---------- hero banner on the Discover screen ---------- */
.kd-hero {
    display: flex; gap: 22px; align-items: center;
    padding: 18px 22px; margin: 6px 0 18px 0;
    border-radius: 20px;
    background: linear-gradient(120deg, rgba(255,111,181,.22), rgba(138,99,255,.22));
    border: 1px solid rgba(255,111,181,.35);
    backdrop-filter: blur(10px); -webkit-backdrop-filter: blur(10px);
}
.kd-hero img { width: 110px; border-radius: 14px; box-shadow: 0 10px 26px rgba(255,105,180,.35); }
.kd-hero .kd-hero-tag { font-size: .78rem; letter-spacing: .6px; opacity: .75; }
.kd-hero .kd-hero-title { font-family: 'Gowun Batang', Georgia, serif; font-size: 1.9rem; font-weight: 700; line-height: 1.2; margin: 2px 0 6px 0; }
.kd-hero .kd-hero-meta { opacity: .85; font-size: .95rem; }

/* ---------- hide the footer and deploy button (the menu stays, so people can switch light/dark theme) ---------- */
footer, [data-testid="stDeployButton"], [data-testid="stDecoration"] { visibility: hidden; height: 0; }

/* ---------- poster placeholder (when a drama has no poster) ---------- */
.kd-noposter {
    aspect-ratio: 2 / 3; width: 100%; border-radius: 14px;
    display: flex; align-items: center; justify-content: center; text-align: center;
    padding: 14px; font-family: 'Gowun Batang', Georgia, serif; font-size: 1.05rem; font-weight: 700;
    color: #fff; background: linear-gradient(160deg, #ff6fb5, #9b6bff); text-shadow: 0 1px 8px rgba(30,10,50,.55);
}

/* ---------- rating badges ---------- */
.kd-badge {
    display: inline-block; padding: 2px 11px; border-radius: 999px;
    font-size: .8rem; font-weight: 600; margin-right: 6px; color: #fff;
}
.kd-gold  { background: linear-gradient(135deg, #ffb84d, #ff8a3d); color: #2b1a00; }
.kd-green { background: linear-gradient(135deg, #3fc99a, #2aa57a); color: #04261b; }
.kd-grey  { background: linear-gradient(135deg, #9a94ad, #787290); }
.kd-votes { font-size: .8rem; opacity: .75; }

/* ---------- soft fade-in on every screen ---------- */
@keyframes kd-fade { from { opacity: 0; transform: translateY(10px); } to { opacity: 1; transform: none; } }
[data-testid="stMainBlockContainer"], .block-container { animation: kd-fade .4s ease both; }

/* ---------- genre chips (six soft colours) ---------- */
.kd-chip { display: inline-block; padding: 2px 11px; margin: 2px 5px 2px 0; border-radius: 999px;
           font-size: .74rem; font-weight: 500; border: 1px solid; }
.kd-c0 { color: #c2307f; background: rgba(255,111,181,.14); border-color: rgba(255,111,181,.45); }
.kd-c1 { color: #6d43d6; background: rgba(155,107,255,.14); border-color: rgba(155,107,255,.45); }
.kd-c2 { color: #a74e14; background: rgba(255,154,86,.16);  border-color: rgba(255,154,86,.50); }
.kd-c3 { color: #177357; background: rgba(63,201,154,.14);  border-color: rgba(63,201,154,.45); }
.kd-c4 { color: #1f6fb5; background: rgba(80,160,255,.14);  border-color: rgba(80,160,255,.45); }
.kd-c5 { color: #a8349a; background: rgba(220,100,230,.14); border-color: rgba(220,100,230,.45); }
html[data-kd="dark"] .kd-c0 { color: #ff9ccd; } html[data-kd="dark"] .kd-c1 { color: #c3a8ff; }
html[data-kd="dark"] .kd-c2 { color: #ffb987; } html[data-kd="dark"] .kd-c3 { color: #7be3bf; }
html[data-kd="dark"] .kd-c4 { color: #9ccaff; } html[data-kd="dark"] .kd-c5 { color: #f0a6f5; }

/* ---------- star rating ---------- */
.kd-stars { color: #ffb84d; letter-spacing: 2px; font-size: .9rem; }
.kd-stars .off { opacity: .28; }

/* ---------- big hero banner with a blurred poster backdrop ---------- */
.kd-hero2 { position: relative; overflow: hidden; display: flex; gap: 26px; align-items: center;
            padding: 26px 28px; margin: 6px 0 20px 0; border-radius: 22px;
            border: 1px solid rgba(255,111,181,.38); box-shadow: 0 14px 40px rgba(155,107,255,.18); }
.kd-hero2 .kd-bg { position: absolute; inset: -30px; background-size: cover; background-position: center;
                   filter: blur(28px) saturate(1.35); opacity: .55; transform: scale(1.1); }
.kd-hero2 .kd-shade { position: absolute; inset: 0;
                      background: linear-gradient(100deg, rgba(255,246,250,.86), rgba(255,246,250,.40)); }
html[data-kd="dark"] .kd-hero2 .kd-shade { background: linear-gradient(100deg, rgba(21,11,38,.88), rgba(21,11,38,.42)); }
.kd-hero2 .kd-poster { position: relative; z-index: 1; width: 150px; border-radius: 16px;
                       box-shadow: 0 14px 30px rgba(255,105,180,.40); }
.kd-hero2 .kd-body { position: relative; z-index: 1; min-width: 0; }
.kd-hero2 .kd-hero-tag { font-size: .78rem; letter-spacing: .8px; text-transform: uppercase; opacity: .8; }
.kd-hero2 .kd-hero-title { font-family: 'Gowun Batang', Georgia, serif; font-size: 2.2rem; font-weight: 700;
                           line-height: 1.15; margin: 4px 0 8px 0; }
.kd-hero2 .kd-hero-syn { font-size: .92rem; opacity: .88; margin: 8px 0 12px 0; max-width: 640px; }
a.kd-btn { display: inline-block; padding: 8px 20px; border-radius: 999px; font-weight: 600; font-size: .88rem;
           text-decoration: none !important; color: #fff !important;
           background: linear-gradient(135deg, #ff5fa8, #9b6bff); box-shadow: 0 8px 20px rgba(255,111,181,.38);
           transition: transform .18s ease, box-shadow .18s ease; }
a.kd-btn:hover { transform: translateY(-2px); box-shadow: 0 12px 26px rgba(255,111,181,.5); }

/* ---------- Netflix-style shelves (scroll sideways) ---------- */
.kd-shelf { display: flex; gap: 14px; overflow-x: auto; padding: 6px 4px 18px 4px; scroll-snap-type: x proximity; }
.kd-card { flex: 0 0 150px; scroll-snap-align: start; transition: transform .22s ease; }
.kd-card:hover { transform: translateY(-6px) scale(1.03); }
.kd-card img, .kd-card .kd-noposter { width: 150px; aspect-ratio: 2 / 3; object-fit: cover; display: block;
                                      border-radius: 14px; box-shadow: 0 8px 18px rgba(80,40,120,.22); }
.kd-card .kd-noposter { font-size: .9rem; }
.kd-card .kd-ct { font-weight: 600; font-size: .85rem; margin-top: 7px; line-height: 1.25; }
.kd-card .kd-cm { font-size: .76rem; opacity: .75; }

/* ---------- Taste Card header with a gradient border ---------- */
.kd-taste { border-radius: 22px; padding: 3px; margin-bottom: 14px;
            background: linear-gradient(135deg, #ff6fb5, #9b6bff 55%, #ff9a56);
            box-shadow: 0 14px 36px rgba(155,107,255,.25); }
.kd-taste-in { border-radius: 19px; padding: 20px 26px; background: rgba(255,255,255,.92); }
html[data-kd="dark"] .kd-taste-in { background: rgba(24,13,44,.94); }
.kd-taste-tag { font-size: .78rem; letter-spacing: .8px; text-transform: uppercase; opacity: .7; }
.kd-taste-title { font-family: 'Gowun Batang', Georgia, serif; font-size: 2.1rem; font-weight: 700; margin: 2px 0 4px 0; }
.kd-taste-line { opacity: .85; margin-bottom: 8px; }

/* ---------- welcome card, empty states, tick animation ---------- */
.kd-welcome { border-radius: 20px; padding: 20px 26px; margin: 4px 0 14px 0;
              background: linear-gradient(120deg, rgba(255,111,181,.20), rgba(155,107,255,.20), rgba(255,154,86,.16));
              border: 1px solid rgba(255,111,181,.35); }
.kd-welcome .kd-hi { font-family: 'Gowun Batang', Georgia, serif; font-size: 1.9rem; font-weight: 700; line-height: 1.2; }
.kd-welcome .kd-sub { opacity: .85; margin-top: 4px; }
.kd-empty { text-align: center; padding: 26px 20px; margin: 10px 0 16px 0; border-radius: 18px;
            border: 2px dashed rgba(155,107,255,.45); background: rgba(155,107,255,.07); }
.kd-empty img { width: 54px; height: 54px; margin-bottom: 6px; }
.kd-empty .kd-empty-title { font-family: 'Gowun Batang', Georgia, serif; font-size: 1.3rem; font-weight: 700; margin-bottom: 4px; }
.kd-empty .kd-empty-tip { opacity: .85; }
.kd-tick { display: flex; align-items: center; gap: 14px; padding: 12px 18px; margin: 6px 0 14px 0; border-radius: 16px;
           background: rgba(63,201,154,.14); border: 1px solid rgba(63,201,154,.5); font-weight: 600; }

/* ---------- poster cards: details slide up on hover ---------- */
.kd-pc { position: relative; overflow: hidden; border-radius: 14px; aspect-ratio: 2 / 3; margin-bottom: .5rem;
         background: rgba(150,130,180,.15); box-shadow: 0 10px 22px rgba(120,80,170,.25); }
.kd-pc img { width: 100%; height: 100%; object-fit: cover; display: block; transition: transform .4s ease; }
.kd-pc:hover img { transform: scale(1.07); }
.kd-pc-ov { position: absolute; left: 0; right: 0; bottom: 0; padding: 26px 12px 12px 12px; color: #fff;
            background: linear-gradient(to top, rgba(12,6,24,.96) 60%, rgba(12,6,24,0));
            transform: translateY(102%); transition: transform .35s cubic-bezier(.2,.8,.2,1); }
.kd-pc:hover .kd-pc-ov { transform: translateY(0); }
.kd-pc-ov .kd-pc-r { font-weight: 600; font-size: .9rem; margin-bottom: 4px; }
.kd-pc-ov .kd-pc-syn { font-size: .74rem; line-height: 1.4; opacity: .92; margin: 4px 0 9px 0;
                       display: -webkit-box; -webkit-line-clamp: 5; -webkit-box-orient: vertical; overflow: hidden; }
.kd-pc-ov a.kd-btn { padding: 5px 15px; font-size: .75rem; }

/* ---------- skeleton cards (grey shapes that shimmer while data loads) ---------- */
@keyframes kd-shimmer { 0% { background-position: 120% 0; } 100% { background-position: -120% 0; } }
.kd-sk-cap { opacity: .75; margin: 2px 0 10px 2px; font-size: .9rem; }
.kd-sk-grid { display: grid; grid-template-columns: repeat(5, 1fr); gap: 1.1rem; margin-bottom: 1rem; }
.kd-sk { border-radius: 14px; background: linear-gradient(100deg, rgba(150,130,180,.16) 30%, rgba(255,255,255,.45) 50%, rgba(150,130,180,.16) 70%);
         background-size: 300% 100%; animation: kd-shimmer 1.4s linear infinite; }
html[data-kd="dark"] .kd-sk { background: linear-gradient(100deg, rgba(255,255,255,.06) 30%, rgba(255,255,255,.16) 50%, rgba(255,255,255,.06) 70%);
                              background-size: 300% 100%; }
.kd-sk-poster { aspect-ratio: 2 / 3; }
.kd-sk-line { height: 12px; margin-top: 10px; border-radius: 8px; }
.kd-sk-line.short { width: 60%; }

/* ---------- polish: heading underline and even spacing ---------- */
.stApp h2::after, .stApp h3::after { content: ""; display: block; width: 56px; height: 3px; border-radius: 3px; margin-top: 7px;
                                     background: linear-gradient(90deg, var(--kd-a, #ff5fa8), var(--kd-b, #9b6bff)); }
.stApp h2 { margin: 1.6rem 0 .9rem 0; }
.stApp h3 { margin: 1.3rem 0 .75rem 0; }
[data-testid="stHorizontalBlock"] { gap: 1.1rem; }
.stApp .stButton > button { border-radius: 12px; }
[data-testid="stImage"] { margin-bottom: .4rem; }
.kd-shelf, .kd-sk-grid { margin-bottom: 1.2rem; }

/* ---------- small screens (phones) ---------- */
@media (max-width: 640px) { .kd-sk-grid { grid-template-columns: repeat(2, 1fr); } }
@media (max-width: 640px) {
    .kd-hero, .kd-hero2 { flex-direction: column; text-align: center; padding: 18px; }
    .kd-hero2 .kd-poster { width: 120px; }
    .kd-hero2 .kd-hero-title { font-size: 1.5rem; }
    .kd-card { flex-basis: 118px; }
    .kd-card img, .kd-card .kd-noposter { width: 118px; }
    .kd-taste-title { font-size: 1.6rem; }
}
</style>

"""

THEME_JS = r"""
(function () {
  // Look at the colour Streamlit really uses for text: light text = dark theme, dark text = light theme.
  // The background then follows the real theme, so words are always readable.
  var win = __PARENT__ ? window.parent : window;      // true only when this script runs inside a small helper iframe
  var doc = win.document;
  var MODE = '__MODE__';                              // chosen with the Dark mode switch in the sidebar
  function detect() {
    if (doc.documentElement.getAttribute('data-kd') !== MODE) { doc.documentElement.setAttribute('data-kd', MODE); }
  }
  detect();
  if (win.__kdThemeTimer) { win.clearInterval(win.__kdThemeTimer); }
  win.__kdThemeTimer = win.setInterval(detect, 400);
})();

(function () {
  var VERSION = 4;                                   // bump when the effect changes
  var win = __PARENT__ ? window.parent : window;      // true only when this script runs inside a small helper iframe
  var doc = win.document;
  var ENABLED = __ENABLED__;

  // an older effect (leaves, falling petals, emojis) may still be running in this browser tab: switch it off
  var old = win.__kdFx;
  if (old && old.v !== VERSION) {
    old.enabled = false;
    ['kd-fx-layer', 'kd-fx-style'].forEach(function (id) {
      var el = doc.getElementById(id);
      if (el && el.parentNode) { el.parentNode.removeChild(el); }
    });
    win.__kdFx = null;
  }

  var fx = win.__kdFx = win.__kdFx || { v: VERSION, enabled: ENABLED, ready: false };
  fx.enabled = ENABLED;

  var layer = doc.getElementById('kd-fx-layer');
  if (layer) { layer.style.display = ENABLED ? 'block' : 'none'; }
  if (!ENABLED || fx.ready) { return; }
  if (win.matchMedia && win.matchMedia('(prefers-reduced-motion: reduce)').matches) { return; }
  fx.ready = true;

  var COLORS = ['var(--kd-a,#ff6fb5)', 'var(--kd-b,#9b6bff)', 'var(--kd-c,#ff9a56)', 'var(--kd-a2,#ff8fbf)'];   // follow the genre colours
  var rand = function (a, b) { return a + Math.random() * (b - a); };

  var style = doc.createElement('style');
  style.id = 'kd-fx-style';
  style.textContent =
    '#kd-fx-layer{position:fixed;inset:0;pointer-events:none;z-index:999990;overflow:hidden}' +
    '.kd-ripple{position:absolute;border:2px solid;border-radius:50%;pointer-events:none;will-change:transform,opacity;' +
    'background:radial-gradient(circle,rgba(var(--kd-a-rgb,255,111,181),.10),transparent 65%);' +
    'box-shadow:0 0 14px rgba(var(--kd-a-rgb,255,111,181),.30),inset 0 0 10px rgba(var(--kd-b-rgb,155,107,255),.16)}' +
    '#kd-glow{position:absolute;width:440px;height:440px;border-radius:50%;left:0;top:0;' +
    'background:radial-gradient(circle,rgba(var(--kd-a-rgb,255,120,190),.20),rgba(var(--kd-b-rgb,138,99,255),.08) 45%,transparent 70%);' +
    'transform:translate3d(-999px,-999px,0);transition:transform .14s ease-out}';
  doc.head.appendChild(style);

  layer = doc.createElement('div');
  layer.id = 'kd-fx-layer';
  doc.body.appendChild(layer);

  var glow = doc.createElement('div');
  glow.id = 'kd-glow';
  layer.appendChild(glow);

  // one water ripple: a ring that grows from the cursor and fades
  function ring(x, y, size, delay, duration) {
    if (layer.childElementCount > 60) { return; }
    var r = doc.createElement('span');
    r.className = 'kd-ripple';
    r.style.left = x + 'px';
    r.style.top = y + 'px';
    r.style.width = size + 'px';
    r.style.height = size + 'px';
    r.style.borderColor = COLORS[Math.floor(Math.random() * COLORS.length)];
    r.style.borderStyle = 'var(--kd-ring-style,solid)';
    r.style.borderWidth = 'var(--kd-ring-w,2px)';
    r.style.opacity = '0';
    layer.appendChild(r);
    if (r.animate) {
      var an = r.animate([
        { transform: 'translate(-50%,-50%) scale(.1)', opacity: 0.8 },
        { transform: 'translate(-50%,-50%) scale(1)', opacity: 0 }
      ], { duration: duration, delay: delay, easing: 'ease-out', fill: 'backwards' });
      an.onfinish = function () { r.remove(); };
    } else {
      setTimeout(function () { r.remove(); }, duration + delay);
    }
  }

  var last = 0, lx = -999, ly = -999;
  function move(x, y) {
    glow.style.transform = 'translate3d(' + (x - 220) + 'px,' + (y - 220) + 'px,0)';
    var now = Date.now();
    var dx = x - lx, dy = y - ly;
    if (now - last < 70 || dx * dx + dy * dy < 900) { return; }     // at least ~30px between ripples
    last = now; lx = x; ly = y;
    ring(x, y, 70, 0, 800);
    ring(x, y, 110, 120, 950);                                     // a second, wider ring right behind it
  }

  doc.addEventListener('mousemove', function (e) { if (fx.enabled) { move(e.clientX, e.clientY); } }, { passive: true });
  doc.addEventListener('touchmove', function (e) {
    if (fx.enabled && e.touches && e.touches[0]) { move(e.touches[0].clientX, e.touches[0].clientY); }
  }, { passive: true });
  doc.addEventListener('click', function (e) {
    if (!fx.enabled) { return; }
    ring(e.clientX, e.clientY, 90, 0, 900);
    ring(e.clientX, e.clientY, 150, 130, 1000);
    ring(e.clientX, e.clientY, 220, 260, 1100);
  }, { passive: true });
})();
"""


def style_chart(chart):
    """Same soft look for every chart (no outer frame, light dotted grid)."""
    ink = "#f3ecff" if is_dark() else "#2b2438"
    return (chart.configure(background="transparent")
                 .configure_view(strokeWidth=0)
                 .configure_axis(gridColor="rgba(150,130,180,.22)", gridDash=[2, 3], domainColor="rgba(150,130,180,.4)",
                                 labelColor=ink, titleColor=ink, tickColor="rgba(150,130,180,.4)")
                 .configure_legend(labelColor=ink, titleColor=ink)
                 .configure_title(color=ink))


# ---- one colour theme per genre (a, b, c = three colours; ring = cursor ring style and width) ----
DEFAULT_THEME = {"a": "#ff5fa8", "b": "#9b6bff", "c": "#ff9a56", "ring": "solid", "w": 2}
GENRE_THEMES = {
    "Romance":   {"a": "#ff5fa8", "b": "#ff8fc7", "c": "#ffb199", "ring": "solid",  "w": 2},
    "Thriller":  {"a": "#d7263d", "b": "#8b1a2b", "c": "#ff7a59", "ring": "double", "w": 4},
    "Horror":    {"a": "#b3122b", "b": "#3b1d4a", "c": "#ef233c", "ring": "double", "w": 4},
    "Fantasy":   {"a": "#8a63ff", "b": "#b79bff", "c": "#5b8dff", "ring": "dashed", "w": 2},
    "Comedy":    {"a": "#ffb020", "b": "#ff7a59", "c": "#ffd966", "ring": "solid",  "w": 2},
    "Mystery":   {"a": "#3d6ee6", "b": "#6a4fd6", "c": "#2b3a67", "ring": "dotted", "w": 3},
    "Crime":     {"a": "#5c6b7a", "b": "#2f4858", "c": "#c1666b", "ring": "dotted", "w": 3},
    "Action":    {"a": "#ff6b2c", "b": "#e63946", "c": "#ffb703", "ring": "solid",  "w": 3},
    "History":   {"a": "#c08a3e", "b": "#8c5a2b", "c": "#e3b778", "ring": "solid",  "w": 2},
    "Family":    {"a": "#34b3a0", "b": "#7bd389", "c": "#ffd166", "ring": "solid",  "w": 2},
    "Music":     {"a": "#d946ef", "b": "#6366f1", "c": "#22d3ee", "ring": "dashed", "w": 2},
    "Sci-Fi":    {"a": "#14b8e6", "b": "#6366f1", "c": "#22d3ee", "ring": "dashed", "w": 2},
    "Medical":   {"a": "#20b2aa", "b": "#3a9ad9", "c": "#7dd3c0", "ring": "solid",  "w": 2},
    "Youth":     {"a": "#ff8c42", "b": "#ff5fa8", "c": "#ffd166", "ring": "solid",  "w": 2},
    "Legal":     {"a": "#4a5fc1", "b": "#7a8cd6", "c": "#c0a060", "ring": "solid",  "w": 2},
    "Sport":     {"a": "#2fbf71", "b": "#1e90ff", "c": "#ffd166", "ring": "solid",  "w": 2},
}


def _rgb(hex_colour):
    return ", ".join(str(int(hex_colour[i:i + 2], 16)) for i in (1, 3, 5))


def _mix(c1, c2, t):
    """Blend two #rrggbb colours (t = 0 gives c1, t = 1 gives c2)."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def current_mood():
    """The genre the visitor picked on Discover (remembered when they move to another screen)."""
    other = st.session_state.get("other_genre")
    chip = st.session_state.get("mood_chip")
    mood = other if other and other != "(none)" else chip
    if mood:
        st.session_state["kd_mood"] = mood
    return st.session_state.get("kd_mood", "Romance")


def _luminance(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return .2126 * c[0] + .7152 * c[1] + .0722 * c[2]


def _contrast(x, y):
    hi, lo = sorted((_luminance(x), _luminance(y)), reverse=True)
    return (hi + .05) / (lo + .05)


def _ensure(colour, bg, target, toward):
    """Move a colour towards black or white until it reaches the wanted contrast (WCAG) against the background."""
    out = colour
    for i in range(1, 21):
        if _contrast(out, bg) >= target:
            break
        out = _mix(colour, toward, i / 20)
    return out


def _button_colours(a, b):
    """(text colour, gradient start, gradient end) for a coloured button: the gradient is nudged until the text reaches 4.5:1."""
    white = min(_contrast("#ffffff", a), _contrast("#ffffff", b))
    ink = min(_contrast("#1d1330", a), _contrast("#1d1330", b))
    if white >= ink:
        return "#ffffff", _ensure(a, "#ffffff", 4.5, "#000000"), _ensure(b, "#ffffff", 4.5, "#000000")
    return "#1d1330", _ensure(a, "#1d1330", 4.5, "#ffffff"), _ensure(b, "#1d1330", 4.5, "#ffffff")


def genre_css(mood):
    """Colours for the page, headings, banners and cursor, taken from the genre's theme."""
    t = GENRE_THEMES.get(mood, DEFAULT_THEME)
    a, b, c = t["a"], t["b"], t["c"]
    ar, br, cr = _rgb(a), _rgb(b), _rgb(c)
    l1, l2, l3 = _mix(a, "#ffffff", .90), _mix(b, "#ffffff", .90), _mix(c, "#ffffff", .90)
    d1, d2, d3 = _mix(a, "#0c0714", .88), _mix(b, "#0c0714", .86), _mix(c, "#0c0714", .92)
    text_l, t1_l, t2_l = _ensure(a, l1, 4.5, "#000000"), _ensure(a, l1, 3.0, "#000000"), _ensure(b, l1, 3.0, "#000000")
    text_d, t1_d, t2_d = _ensure(a, d1, 4.5, "#ffffff"), _ensure(a, d1, 3.0, "#ffffff"), _ensure(b, d1, 3.0, "#ffffff")
    on, btn_a, btn_b = _button_colours(a, b)
    return f"""<style>
:root {{ --kd-a: {a}; --kd-b: {b}; --kd-c: {c}; --kd-a2: {_mix(a, "#ffffff", .35)};
         --kd-a-rgb: {ar}; --kd-b-rgb: {br}; --kd-c-rgb: {cr};
         --kd-ring-style: {t["ring"]}; --kd-ring-w: {t["w"]}px;
         --kd-text: {text_l}; --kd-t1: {t1_l}; --kd-t2: {t2_l}; --kd-on: {on}; --kd-ba: {btn_a}; --kd-bb: {btn_b}; }}
html[data-kd="dark"] {{ --kd-text: {text_d}; --kd-t1: {t1_d}; --kd-t2: {t2_d}; }}
.stApp {{ background:
    radial-gradient(900px 520px at 8% -8%, rgba({ar}, .40), transparent 60%),
    radial-gradient(800px 560px at 100% 6%, rgba({br}, .36), transparent 58%),
    radial-gradient(900px 600px at 50% 115%, rgba({cr}, .32), transparent 60%),
    linear-gradient(160deg, {l1} 0%, {l2} 50%, {l3} 100%); background-attachment: fixed; }}
html[data-kd="dark"] .stApp {{ background:
    radial-gradient(1000px 560px at 8% -8%, rgba({ar}, .26), transparent 60%),
    radial-gradient(900px 600px at 100% 6%, rgba({br}, .26), transparent 58%),
    radial-gradient(900px 620px at 50% 118%, rgba({cr}, .15), transparent 60%),
    linear-gradient(160deg, {d1} 0%, {d2} 48%, {d3} 100%); background-attachment: fixed; }}
.stApp h1 {{ background: linear-gradient(90deg, var(--kd-t1), var(--kd-t2)); -webkit-background-clip: text; background-clip: text; }}
.stApp h2 {{ border-left-color: {a}; }}
[data-testid="stSidebar"] {{ border-right-color: rgba({ar}, .28) !important; }}
.stButton > button:hover, [data-testid="stLinkButton"] a:hover {{ border-color: {a} !important; color: var(--kd-text) !important; }}
.kd-hero2 {{ border-color: rgba({ar}, .40); box-shadow: 0 14px 40px rgba({br}, .20); }}
.kd-hero2 .kd-poster {{ box-shadow: 0 14px 30px rgba({ar}, .40); }}
a.kd-btn {{ background: linear-gradient(135deg, {btn_a}, {btn_b}); color: var(--kd-on) !important; box-shadow: 0 8px 20px rgba({ar}, .38); }}
.kd-welcome {{ background: linear-gradient(120deg, rgba({ar}, .20), rgba({br}, .18), rgba({cr}, .16)); border-color: rgba({ar}, .35); }}
.kd-taste {{ background: linear-gradient(135deg, {a}, {b} 55%, {c}); }}
.kd-empty {{ border-color: rgba({br}, .50); background: rgba({br}, .08); }}
.kd-pc {{ box-shadow: 0 10px 22px rgba({br}, .28); }}
</style>"""


KFLIX_EXTRA_CSS = r"""<style>
/* ---- hero: bigger, more like a cinema banner ---- */
.kd-hero2 { min-height: 300px; }
.kd-hero2 .kd-poster { width: 190px; }
.kd-hero2 .kd-hero-title { font-size: 2.6rem; }
@media (max-width: 760px) { .kd-hero2 .kd-poster { width: 120px; } .kd-hero2 .kd-hero-title { font-size: 1.5rem; } }
/* ---- play button that appears over a poster ---- */
.kd-imgwrap { position: relative; }
.kd-play { position: absolute; inset: 0; margin: auto; width: 46px; height: 46px; border-radius: 50%;
           background: rgba(20,10,40,.62); color: #fff !important; display: flex; align-items: center;
           justify-content: center; text-decoration: none !important; opacity: 0; transition: opacity .2s ease; }
.kd-imgwrap:hover .kd-play { opacity: 1; }
/* ---- actor profile ---- */
.kd-actor { display: flex; gap: 22px; align-items: center; flex-wrap: wrap; margin: 6px 0 14px 0; }
.kd-ava { width: 104px; height: 104px; border-radius: 50%; color: var(--kd-on, #fff); font-size: 2.4rem; font-weight: 800;
          display: flex; align-items: center; justify-content: center;
          background: linear-gradient(135deg, var(--kd-a, #ff5fa8), var(--kd-b, #9b6bff));
          box-shadow: 0 10px 26px rgba(var(--kd-a-rgb, 255,95,168), .38); }
.kd-an { font-family: 'Gowun Batang', Georgia, serif; font-size: 2rem; font-weight: 700; line-height: 1.1; }
.kd-stats { display: flex; gap: 10px; flex-wrap: wrap; margin-top: 8px; }
.kd-stat { padding: 6px 14px; border-radius: 14px; border: 1px solid rgba(var(--kd-a-rgb, 255,95,168), .35);
           background: rgba(255,255,255,.55); font-size: .85rem; }
.kd-stat b { font-size: 1.05rem; }
html[data-kd="dark"] .kd-stat, html[data-kd="dark"] .kd-bdg, html[data-kd="dark"] .kd-card2 { background: rgba(255,255,255,.06); }
/* ---- badges ---- */
.kd-bdgs { display: flex; flex-wrap: wrap; gap: 12px; margin: 8px 0 16px 0; }
.kd-bdg { width: 200px; padding: 14px; border-radius: 16px; border: 1px solid rgba(var(--kd-a-rgb, 255,95,168), .38);
          background: rgba(255,255,255,.55); }
.kd-bdg .ic { font-size: 2rem; line-height: 1.1; } .kd-bdg .nm { font-weight: 700; margin-top: 2px; }
.kd-bdg .ds { font-size: .78rem; opacity: .75; }
.kd-bdg.off { filter: grayscale(1); opacity: .55; }
.kd-bar { height: 6px; border-radius: 99px; background: rgba(150,130,180,.28); margin: 9px 0 3px 0; overflow: hidden; }
.kd-bar > i { display: block; height: 100%; background: linear-gradient(90deg, var(--kd-a, #ff5fa8), var(--kd-b, #9b6bff)); }
/* ---- About page cards ---- */
.kd-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 12px; margin: 8px 0 18px 0; }
.kd-card2 { padding: 14px 16px; border-radius: 16px; border: 1px solid rgba(var(--kd-a-rgb, 255,95,168), .30);
            background: rgba(255,255,255,.55); }
.kd-card2 .h { font-weight: 700; } .kd-card2 .d { font-size: .85rem; opacity: .8; margin-top: 2px; }
/* ======================= polish: look and feel ======================= */
html { scroll-behavior: smooth; }
::selection { background: rgba(var(--kd-a-rgb, 255,95,168), .35); }
* { scrollbar-width: thin; scrollbar-color: rgba(var(--kd-a-rgb, 255,95,168), .55) transparent; }
footer, [data-testid="stAppDeployButton"], [data-testid="stDecoration"] { display: none !important; }
@keyframes kdUp { from { opacity: 0; transform: translateY(12px); } to { opacity: 1; transform: none; } }
.kd-card, .kd-pc, .kd-bdg, .kd-card2, .kd-stat, .kd-tile { animation: kdUp .55s ease both; }
.stButton > button { transition: transform .18s ease, box-shadow .18s ease, background .18s ease; }
.stButton > button:hover { transform: translateY(-2px); box-shadow: 0 10px 22px rgba(var(--kd-a-rgb, 255,95,168), .30); }
button[kind="primary"], [data-testid="stBaseButton-primary"] {
    background: linear-gradient(90deg, var(--kd-ba, var(--kd-a, #ff5fa8)), var(--kd-bb, var(--kd-b, #9b6bff))) !important;
    color: var(--kd-on, #fff) !important; border: 0 !important; border-radius: 999px !important; font-weight: 700 !important;
    padding: .55rem 1.6rem !important; box-shadow: 0 10px 24px rgba(var(--kd-a-rgb, 255,95,168), .35); }
button[kind="primary"] *, [data-testid="stBaseButton-primary"] * { color: var(--kd-on, #fff) !important; }
/* sidebar menu as pills (works for the newer and the older Streamlit radio) */
:is(.st-key-kd_main, .st-key-kd_tech) [role="radiogroup"] { gap: 3px; }
:is(.st-key-kd_main, .st-key-kd_tech) [data-testid="stRadioOption"], :is(.st-key-kd_main, .st-key-kd_tech) label[data-baseweb="radio"] {
    padding: 9px 14px; border-radius: 12px; width: 100%; cursor: pointer; margin: 0;
    transition: background .15s ease, transform .15s ease; }
:is(.st-key-kd_main, .st-key-kd_tech) [data-testid="stRadioOption"]:hover, :is(.st-key-kd_main, .st-key-kd_tech) label[data-baseweb="radio"]:hover {
    background: rgba(var(--kd-a-rgb, 255,95,168), .13); transform: translateX(3px); }
:is(.st-key-kd_main, .st-key-kd_tech) [data-testid="stRadioOption"] > div > div:first-child { display: none; }
:is(.st-key-kd_main, .st-key-kd_tech) label[data-baseweb="radio"] > div:first-of-type { display: none; }
:is(.st-key-kd_main, .st-key-kd_tech) [data-testid="stRadioOption"]:has(input:checked), :is(.st-key-kd_main, .st-key-kd_tech) label[data-baseweb="radio"]:has(input:checked) {
    font-weight: 700; box-shadow: inset 3px 0 0 var(--kd-a, #ff5fa8);
    background: linear-gradient(90deg, rgba(var(--kd-a-rgb, 255,95,168), .26), rgba(var(--kd-b-rgb, 155,107,255), .16)); }
/* About page: hero, scrolling poster wall, big numbers */
.kd-ab-hero { padding: 26px 4px 4px 4px; }
.kd-ab-k { letter-spacing: .34em; font-size: .78rem; font-weight: 700; color: var(--kd-text, var(--kd-a, #ff5fa8)); }
.kd-ab-t { font-family: 'Gowun Batang', Georgia, serif; font-weight: 700; font-size: clamp(2.2rem, 5.5vw, 4rem);
           line-height: 1.05; margin: .25em 0 .3em 0; background: linear-gradient(100deg, var(--kd-t1, var(--kd-a, #ff5fa8)), var(--kd-t2, var(--kd-b, #9b6bff)));
           -webkit-background-clip: text; background-clip: text; color: transparent; -webkit-text-fill-color: transparent; }
.kd-ab-s { max-width: 640px; font-size: 1.05rem; opacity: .82; line-height: 1.55; }
.kd-marq { overflow: hidden; margin: 18px 0 8px 0; padding: 10px 0 16px 0;
           -webkit-mask-image: linear-gradient(90deg, transparent, #000 7%, #000 93%, transparent);
           mask-image: linear-gradient(90deg, transparent, #000 7%, #000 93%, transparent); }
.kd-marq-in { display: flex; width: max-content; animation: kdMarq 55s linear infinite; }
.kd-marq:hover .kd-marq-in { animation-play-state: paused; }
.kd-marq img { height: 200px; width: 133px; object-fit: cover; border-radius: 12px; margin-right: 14px; flex: 0 0 auto;
               box-shadow: 0 10px 22px rgba(var(--kd-b-rgb, 155,107,255), .30); transition: transform .25s ease; }
.kd-marq img:hover { transform: translateY(-8px) scale(1.05); }
@keyframes kdMarq { from { transform: translateX(0); } to { transform: translateX(-50%); } }
.kd-tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin: 10px 0 20px 0; }
.kd-tile { padding: 18px 18px 14px 18px; border-radius: 18px; border: 1px solid rgba(var(--kd-a-rgb, 255,95,168), .30);
           background: rgba(255,255,255,.55); }
.kd-tile .n { font-family: 'Poppins', sans-serif; font-weight: 800; font-size: 2.2rem; line-height: 1.1;
              background: linear-gradient(100deg, var(--kd-t1, var(--kd-a, #ff5fa8)), var(--kd-t2, var(--kd-b, #9b6bff)));
              -webkit-background-clip: text; background-clip: text; color: transparent; -webkit-text-fill-color: transparent; }
.kd-tile .l { font-size: .85rem; opacity: .75; }
html[data-kd="dark"] .kd-tile { background: rgba(255,255,255,.06); }
.kd-footer { text-align: center; opacity: .6; font-size: .8rem; letter-spacing: .12em; padding: 40px 0 10px 0; }
.kd-footer b { color: var(--kd-text, var(--kd-a, #ff5fa8)); }
/* ---- people who asked their device for less motion: no marquee, fades, slides or hover jumps ---- */
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { animation: none !important; transition: none !important; scroll-behavior: auto !important; }
  .kd-marq { overflow-x: auto; -webkit-mask-image: none; mask-image: none; }
  .kd-pc:hover img, .kd-imgwrap:hover img, .stButton > button:hover { transform: none !important; }
}
</style>"""


def apply_theme(effect_on):
    """Colours and glass look (CSS) plus the optional cursor petals (JavaScript)."""
    st.markdown(THEME_CSS, unsafe_allow_html=True)
    st.markdown(KFLIX_EXTRA_CSS, unsafe_allow_html=True)                  # Top 10, badges, actor page, bigger hero
    mood_now = current_mood()
    if not st.session_state.get("kd_mood_colours", True):                # switch off: always the pink KFlix colours
        mood_now = "Romance"
    st.markdown(genre_css(mood_now), unsafe_allow_html=True)             # colours of the chosen genre
    st.markdown(force_theme_css(is_dark()), unsafe_allow_html=True)         # Light / Dark switch for Streamlit's own widgets
    js = THEME_JS.replace("__ENABLED__", "true" if effect_on else "false").replace("__MODE__", "dark" if is_dark() else "light")
    try:
        # newer Streamlit: the script runs inside the app page itself (also when the app is embedded, e.g. on Streamlit Cloud)
        st.html(f"<script>{js.replace('__PARENT__', 'false')}</script>", unsafe_allow_javascript=True)
    except TypeError:
        import streamlit.components.v1 as components                        # older Streamlit: helper iframe, so use its parent
        components.html(f"<script>{js.replace('__PARENT__', 'true')}</script>", height=0)


apply_theme(st.session_state.get("fx_on", False))




def new_connection():
    return psycopg2.connect(host=DB_HOST, port=DB_PORT, dbname=DB_NAME, user=DB_USER,
                            password=DB_PASSWORD, sslmode=DB_SSLMODE, connect_timeout=15,
                            keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=3)


@st.cache_resource                       # connect once and reuse the connection
def get_connection():
    return new_connection()


def run_query(sql, params=None):
    """Run a SELECT and return the result as a table (DataFrame)."""
    for attempt in (1, 2):
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                cols = [c[0] for c in cur.description]
                rows = cur.fetchall()
            return pd.DataFrame(rows, columns=cols)
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            get_connection.clear()       # online databases go to sleep: connect again once
            if attempt == 2:
                raise
        except Exception:
            conn.rollback()              # a failed query must not block the next one
            raise


def run_command(sql, params=None):
    """Run an INSERT, UPDATE or DELETE and save it (commit)."""
    for attempt in (1, 2):
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
            conn.commit()
            return
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            get_connection.clear()
            if attempt == 2:
                raise
        except Exception:
            conn.rollback()
            raise


def has(value):
    """True when a cell really holds something (not None, NaN or empty text)."""
    if value is None:
        return False
    if isinstance(value, float) and pd.isna(value):
        return False
    return str(value).strip() != ""


_button_counter = itertools.count()      # gives every Trailer button its own key


def youtube_search_url(title, year=None):
    year_text = f" {int(year)}" if has(year) else ""
    return ("https://www.youtube.com/results?search_query="
            + quote_plus(f"{title}{year_text} korean drama official trailer"))


@st.cache_data(ttl=30 * 24 * 3600, max_entries=1000, show_spinner=False)
def find_trailer(title, year):
    """Ask YouTube for the top result for '<title> <year> korean drama official trailer'.
    Returns (video id, video title). A failed search raises an error, so it is never cached.
    A search costs 100 of the 10,000 free units per day, so every answer is remembered for 30 days."""
    year_text = f" {year}" if year else ""
    params = {"part": "snippet", "type": "video", "videoEmbeddable": "true", "maxResults": 1,
              "q": f"{title}{year_text} korean drama official trailer", "key": YOUTUBE_API_KEY}
    try:
        with urllib.request.urlopen("https://www.googleapis.com/youtube/v3/search?" + urlencode(params),
                                    timeout=10) as resp:
            data = json.load(resp)
    except urllib.error.HTTPError as e:
        try:
            err = json.load(e)["error"]
            reason = f'{err["errors"][0]["reason"]}: {err.get("message", "")}'[:220]   # what YouTube says
        except Exception:
            reason = f"HTTP {e.code}"
        raise RuntimeError(reason)
    items = data.get("items", [])
    if not items:
        raise LookupError("YouTube found no video")
    return items[0]["id"]["videoId"], html.unescape(items[0]["snippet"]["title"])


def set_trailer(title, year, where):
    st.session_state["trailer"] = {"title": title, "year": year, "where": where}


def clear_trailer():
    st.session_state.pop("trailer", None)


def trailer_button(title, year=None, where=""):
    """Small button under a drama. It only remembers the choice; the player is drawn at the top of the page."""
    st.button("▶ Trailer", key=f"trailer_{where}_{next(_button_counter)}",
              on_click=set_trailer, args=(title, year, where))


def trailer_player(where):
    """Plays the chosen trailer inside the page (call it near the top of a screen)."""
    t = st.session_state.get("trailer")
    if not t or t["where"] != where:
        return
    title, year = t["title"], t["year"]
    year_text = f" ({int(year)})" if has(year) else ""
    with st.container(border=True):
        head, close = st.columns([6, 1])
        head.subheader(tf("Trailer: {title}{year}", title=title, year=year_text))
        close.button("Close", key=f"trailer_close_{where}", on_click=clear_trailer)
        if not YOUTUBE_API_KEY:
            st.info("To play trailers inside the app, add YOUTUBE_API_KEY to the secrets. "
                    "Until then, use the YouTube link below.")
        else:
            try:
                video_id, video_title = find_trailer(title, int(year) if has(year) else None)
                st.video(f"https://www.youtube.com/watch?v={video_id}")
                st.caption(f"Top YouTube result: {video_title}")
            except Exception as e:
                st.warning(f"Could not load the trailer ({e}).")
        st.markdown(f"[Not the right video? Search YouTube yourself]({youtube_search_url(title, year)})")


def poster_placeholder(title):
    """Pink-purple card with the drama name, shown when there is no poster."""
    st.markdown(f'<div class="kd-noposter">{html.escape(str(title))}</div>', unsafe_allow_html=True)


def rating_badge(rating, votes=None):
    """Small coloured pill: 9 or more gold, 8 or more green, the rest grey."""
    try:
        r = float(rating)
    except (TypeError, ValueError):
        return ""
    kind = "kd-gold" if r >= 9 else "kd-green" if r >= 8 else "kd-grey"
    votes_text = ""
    if has(votes):
        votes_text = f'<span class="kd-votes">{int(votes):,} votes</span>'
    return f'<span class="kd-badge {kind}">★ {r:.1f}</span>{votes_text}'


@st.cache_data(ttl=3600, show_spinner=False)
def synopses_for(ids):
    """Short story text for some dramas: {drama_id: text} (empty when the table has no story column)."""
    col = synopsis_column()
    if not col or not ids:
        return {}
    df = run_query(f"SELECT drama_id, {col} AS synopsis FROM drama WHERE drama_id = ANY(%s)", ([_py(i) for i in ids],))
    return {r["drama_id"]: str(r["synopsis"]).strip() for _, r in df.iterrows() if has(r["synopsis"])}


def poster_card(row, syn=None):
    """Poster whose details (rating, story, trailer link) slide up when the mouse is over it."""
    title = html.escape(str(row["title"]))
    poster = html.escape(str(row["poster_url"]), quote=True)
    link = html.escape(youtube_search_url(row["title"], row["start_year"]), quote=True)
    score = f"★ {float(row['rating']):.1f} " if has(row["rating"]) else ""
    if syn:
        text = syn if len(syn) <= 200 else syn[:197].rsplit(" ", 1)[0] + "..."
        body = f'<div class="kd-pc-syn">{html.escape(text)}</div>'
    else:
        body = '<div style="height:6px"></div>'            # no story in the database: just rating and trailer
    return ('<div class="kd-pc">'
            f'<img src="{poster}" alt="{title}" loading="lazy">'
            f'<div class="kd-pc-ov"><div class="kd-pc-r">{score}{stars(row["rating"])}</div>{body}'
            f'<a class="kd-btn" href="{link}" target="_blank" rel="noopener">Watch trailer</a></div></div>')


def skeleton_cards(n=10, caption="Loading..."):
    caption = t(caption)
    """Grey placeholder cards that shimmer while the real posters are on their way."""
    card = ('<div><div class="kd-sk kd-sk-poster"></div><div class="kd-sk kd-sk-line"></div>'
            '<div class="kd-sk kd-sk-line short"></div></div>')
    return f'<div class="kd-sk-cap">{html.escape(caption)}</div><div class="kd-sk-grid">{card * n}</div>'


def show_posters(df, per_row=5):
    """Show dramas as a wall of posters, one card per drama."""
    syns = {}
    favs = fav_ids()
    if "drama_id" in df.columns:
        try:
            syns = synopses_for(tuple(df["drama_id"]))
        except Exception:
            syns = {}
    for start in range(0, len(df), per_row):
        cols = st.columns(per_row)
        for col, (_, row) in zip(cols, df.iloc[start:start + per_row].iterrows()):
            with col:
                if has(row["poster_url"]):
                    st.markdown(poster_card(row, syns.get(row.get("drama_id"))), unsafe_allow_html=True)
                else:
                    poster_placeholder(row["title"])
                year = "" if pd.isna(row["start_year"]) else f" ({int(row['start_year'])})"
                st.markdown(f"**{row['title']}**{year}")
                st.markdown(rating_badge(row["rating"], row["votes"]) + "<br>" + stars(row["rating"])
                            + "<br>" + genre_chips(row.get("genres")), unsafe_allow_html=True)
                st.caption(row["lead_actors"] if has(row["lead_actors"]) else "Leads: unknown")
                trailer_button(row["title"], row["start_year"], "disc")
                heart_button(row.get("drama_id"), "disc", favs)


LOADING_LINES = ["Finding your perfect drama...", "Dimming the lights...", "Pouring the tea...",
                 "Searching for a plot twist...", "Grabbing the tissues..."]


def stars(rating):
    """Five stars out of a 10-point rating (8.6 shows 4 full stars and 1 faded)."""
    try:
        n = max(0, min(5, round(float(rating) / 2)))
    except (TypeError, ValueError):
        return ""
    return f'<span class="kd-stars">{"★" * n}<span class="off">{"★" * (5 - n)}</span></span>'


def genre_chips(genres_text, limit=3):
    """Small coloured pills, one per genre (the colour depends on the genre name, so it is always the same)."""
    if not has(genres_text):
        return ""
    out = []
    for g in [x.strip() for x in str(genres_text).split(",") if x.strip()][:limit]:
        colour = sum(ord(ch) for ch in g) % 6
        out.append(f'<span class="kd-chip kd-c{colour}">{html.escape(g)}</span>')
    return "".join(out)


@st.cache_data(ttl=86400, show_spinner=False)
def synopsis_column():
    """Name of the text column that holds the story of a drama (None if the table has none)."""
    try:
        found = run_query("""SELECT column_name FROM information_schema.columns
                             WHERE table_name = 'drama' AND table_schema = ANY (current_schemas(false))
                               AND data_type IN ('text', 'character varying', 'character')""")["column_name"].tolist()
    except Exception:
        return None
    for name in ("synopsis", "description", "overview", "plot", "summary", "story", "plot_summary", "storyline"):
        if name in found:
            return name
    for name in found:                                   # any other column that looks like a story
        if any(word in name.lower() for word in ("synops", "descr", "overview", "plot", "summar", "story")):
            return name
    return None


GENRES_SUB = ("(SELECT STRING_AGG(g2.name, ', ' ORDER BY g2.name) FROM drama_genre dg2 "
              "JOIN genre g2 ON g2.genre_id = dg2.genre_id WHERE dg2.drama_id = d.drama_id)")


@st.cache_data(ttl=3600, show_spinner=False)
def day_candidates():
    """Well rated, popular dramas with a poster: the pool for 'Drama of the day'."""
    col = synopsis_column()
    syn = f"d.{col}" if col else "NULL"
    return run_query(f"""SELECT d.drama_id, d.title, d.start_year, d.rating, d.votes, d.poster_url,
                                {GENRES_SUB} AS genres, {syn} AS synopsis
                         FROM drama d
                         WHERE d.rating >= 8 AND d.votes >= 20000 AND d.poster_url IS NOT NULL
                         ORDER BY d.drama_id""")


def render_hero(r, tag):
    """Big banner: blurred poster as backdrop, poster, title, stars, genre chips, story and a trailer link."""
    year = f" ({int(r['start_year'])})" if has(r["start_year"]) else ""
    poster = html.escape(str(r["poster_url"]), quote=True)
    syn = ""
    if has(r.get("synopsis")):
        text = str(r["synopsis"]).strip()
        text = text if len(text) <= 230 else text[:227].rsplit(" ", 1)[0] + "..."
        syn = f'<div class="kd-hero-syn">{html.escape(text)}</div>'
    link = html.escape(youtube_search_url(r["title"], r["start_year"]), quote=True)
    st.markdown(
        '<div class="kd-hero2">'
        f'<div class="kd-bg" style="background-image:url(\'{poster}\')"></div><div class="kd-shade"></div>'
        f'<img class="kd-poster" src="{poster}" alt="poster">'
        f'<div class="kd-body"><div class="kd-hero-tag">{html.escape(t(tag))}</div>'
        f'<div class="kd-hero-title">{html.escape(str(r["title"]))}{year}</div>'
        f'<div>{rating_badge(r["rating"], r["votes"])} {stars(r["rating"])}</div>'
        f'<div style="margin-top:6px">{genre_chips(r.get("genres"), 4)}</div>'
        f'{syn}'
        f'<a class="kd-btn" href="{link}" target="_blank" rel="noopener">▶ Watch trailer</a></div>'
        '</div>', unsafe_allow_html=True)


SHELVES = {
    "Top rated by the crowd": ("rating IS NOT NULL AND votes >= 50000", "rating DESC, votes DESC"),
    "Hidden gems": ("rating >= 8.5 AND votes BETWEEN 100 AND 1999", "rating DESC, votes DESC"),
    "Fan favourites": ("rating >= 8 AND votes >= 50000", "votes DESC"),
    "Fresh and well rated": ("rating >= 7.8 AND votes >= 2000 AND start_year >= (SELECT MAX(start_year) - 2 FROM drama)",
                                "rating DESC, votes DESC"),
}


@st.cache_data(ttl=3600, show_spinner=False)
def shelf_data(where, order):
    # `where` and `order` come from the SHELVES dictionary above, never from the visitor
    return run_query(f"SELECT title, start_year, rating, poster_url FROM drama "
                     f"WHERE poster_url IS NOT NULL AND {where} ORDER BY {order} LIMIT 14")


def shelf(df):
    """One row of posters that scrolls sideways."""
    cards = []
    for _, r in df.iterrows():
        title = html.escape(str(r["title"]))
        if has(r["poster_url"]):
            img = f'<img src="{html.escape(str(r["poster_url"]), quote=True)}" alt="{title}" loading="lazy">'
        else:
            img = f'<div class="kd-noposter">{title}</div>'
        year = f" · {int(r['start_year'])}" if has(r["start_year"]) else ""
        score = f"★ {float(r['rating']):.1f}" if has(r["rating"]) else ""
        link = html.escape(youtube_search_url(r["title"], r["start_year"]), quote=True)
        play = f'<a class="kd-play" href="{link}" target="_blank" rel="noopener" title="Trailer">▶</a>'
        cards.append(f'<div class="kd-card"><div class="kd-imgwrap">{img}{play}</div>'
                     f'<div class="kd-ct">{title}</div><div class="kd-cm">{score}{year}</div></div>')
    st.markdown('<div class="kd-shelf">' + "".join(cards) + '</div>', unsafe_allow_html=True)


def named_shelf(label):
    where, order = SHELVES[label]
    try:
        df = shelf_data(where, order)
    except Exception:
        return                                           # decoration only: never break the page
    if not df.empty:
        st.subheader(label)
        shelf(df)


STATS_SQL = """
SELECT (SELECT COUNT(*) FROM drama)                         AS dramas,
       (SELECT ROUND(AVG(rating), 2) FROM drama)            AS avg_rating,
       (SELECT COUNT(*) FROM actor)                         AS actors,
       (SELECT MIN(start_year) FROM drama)                  AS first_year,
       (SELECT MAX(start_year) FROM drama)                  AS last_year
"""


@st.cache_data(ttl=3600, show_spinner=False)
def stats_row():
    return run_query(STATS_SQL)


def stats_strip():
    """Four small cards with live numbers from the database."""
    try:
        r = stats_row().iloc[0]
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Dramas", f"{int(r['dramas']):,}")
        c2.metric("Average rating", f"{float(r['avg_rating']):.2f}")
        c3.metric("Actors", f"{int(r['actors']):,}")
        c4.metric("Years covered", f"{int(r['first_year'])} to {int(r['last_year'])}")
    except Exception:
        return                                           # decoration only: never break the page


def hero_banner():
    """Big banner at the top of Discover: a random top drama. It changes on every browser refresh
    (a new visit) and with the button, but stays put while you use the filters."""
    try:
        df = day_candidates()
    except Exception:
        return                                           # the banner is only decoration: never break the page
    if df.empty:
        return
    pool = df.sort_values(["rating", "votes"], ascending=False).head(30).reset_index(drop=True)
    if st.session_state.get("hero_id") not in pool["drama_id"].tolist():
        import random
        st.session_state["hero_id"] = random.choice(pool["drama_id"].tolist())
    r = pool[pool["drama_id"] == st.session_state["hero_id"]].iloc[0]
    render_hero(r, "Tonight's top pick")
    b1, b2, b3, _ = st.columns([2.2, 1.2, 1.2, 4])
    again = b1.button("Show me another top pick", key="hero_next")
    with b2:
        trailer_button(r["title"], r["start_year"], "disc")          # plays inside the app when a YouTube key is set
    with b3:
        heart_button(r["drama_id"], "hero", fav_ids())               # save the banner drama as a favourite
    if again:
        others = [i for i in pool["drama_id"].tolist() if i != st.session_state["hero_id"]]
        import random
        st.session_state["hero_id"] = random.choice(others)
        st.rerun()


# ---------------------------------------------------------------------------
# Screen 1: Discover (mood picker, beginner picks, poster wall, surprise me)
# Query behind it: Q7 in 3_questions.sql
# ---------------------------------------------------------------------------
PICKS_SQL = """
SELECT d.drama_id, d.title, d.start_year, d.rating, d.votes, d.poster_url,
       STRING_AGG(a.name, ', ' ORDER BY dl.lead_order) AS lead_actors,     -- main leads in one cell
       (SELECT STRING_AGG(g2.name, ', ' ORDER BY g2.name) FROM drama_genre dg2 JOIN genre g2 ON g2.genre_id = dg2.genre_id WHERE dg2.drama_id = d.drama_id) AS genres
FROM drama d
JOIN drama_lead dl ON dl.drama_id = d.drama_id                             -- join 1: drama -> its leads
JOIN actor a       ON a.actor_id  = dl.actor_id                            -- join 2: lead -> actor name
WHERE d.rating >= %s                                                       -- well rated...
  AND d.votes  >= %s                                                       -- ...and popular enough
  AND EXISTS (SELECT 1                                                     -- only the chosen genre
              FROM drama_genre dg
              JOIN genre g ON g.genre_id = dg.genre_id
              WHERE dg.drama_id = d.drama_id AND g.name = %s)
GROUP BY d.drama_id, d.title, d.start_year, d.rating, d.votes, d.poster_url
ORDER BY {order}
LIMIT %s
"""


# ---------------------------------------------------------------------------
# Favourites (a heart on each poster) - table is created automatically the first time
# ---------------------------------------------------------------------------
@st.cache_resource
def ensure_favorite_table():
    try:
        run_command("""CREATE TABLE IF NOT EXISTS favorite (
                           user_id  INTEGER NOT NULL,
                           drama_id TEXT    NOT NULL,
                           added_on DATE    NOT NULL DEFAULT CURRENT_DATE,
                           PRIMARY KEY (user_id, drama_id))""")
        return True
    except Exception:
        return False


def fav_ids():
    """Set of drama ids the signed-in visitor saved as favourites (empty when nobody is signed in)."""
    uid = st.session_state.get("user_id")
    if uid is None or not ensure_favorite_table():
        return set()
    try:
        return set(run_query("SELECT drama_id FROM favorite WHERE user_id = %s", (uid,))["drama_id"].tolist())
    except Exception:
        return set()


def toggle_fav(drama_id, was_fav):
    uid = st.session_state.get("user_id")
    if uid is None:
        st.toast("Sign in on the My list screen first, then you can save favourites.")
        return
    try:
        if was_fav:
            run_command("DELETE FROM favorite WHERE user_id = %s AND drama_id = %s", (uid, drama_id))
        else:
            run_command("INSERT INTO favorite (user_id, drama_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", (uid, drama_id))
    except Exception:
        st.toast("Could not save the favourite (the favourite table could not be created).")


def heart_button(drama_id, ctx, favs):
    """Small toggle under a poster: a heart outline to save, a filled heart when saved."""
    if drama_id is None:
        return
    drama_id = _py(drama_id)
    saved = drama_id in favs
    st.button("♥ Saved" if saved else "♡ Save", key=f"fav_{ctx}_{drama_id}", on_click=toggle_fav, args=(drama_id, saved))


def show_drama_detail(ident, tag="Search result", ctx="detail"):
    """Big card for one drama (poster, rating, genres, story, leads, trailer link and heart)."""
    col = synopsis_column()
    syn = f"d.{col}" if col else "NULL"
    df = run_query(f"""SELECT d.drama_id, d.title, d.start_year, d.rating, d.votes, d.poster_url,
                              {GENRES_SUB} AS genres, {syn} AS synopsis,
                              (SELECT STRING_AGG(a.name, ', ' ORDER BY dl.lead_order)
                               FROM drama_lead dl JOIN actor a ON a.actor_id = dl.actor_id
                               WHERE dl.drama_id = d.drama_id) AS leads
                       FROM drama d WHERE d.drama_id = %s""", (_py(ident),))
    if df.empty:
        empty_state("We could not find that drama", "Try another one.")
        return
    r = df.iloc[0]
    if has(r["poster_url"]):
        render_hero(r, tag)
    else:
        st.subheader(str(r["title"]))
        st.markdown(rating_badge(r["rating"], r["votes"]) + " " + stars(r["rating"]) + "<br>"
                    + genre_chips(r["genres"], 4), unsafe_allow_html=True)
    if has(r["leads"]):
        st.caption(tf("Leads: {x}", x=r["leads"]))
    heart_button(r["drama_id"], ctx, fav_ids())


# ---------------------------------------------------------------------------
# Charts: hover shows text, click shows the poster card
# ---------------------------------------------------------------------------
def chart_with_click(chart, key, fields, name="pick"):
    """Draw the chart. Returns the clicked points (a list), or [] when nothing is clicked."""
    try:
        chart = chart.add_params(alt.selection_point(name=name, fields=fields))
        event = st.altair_chart(style_chart(chart), width="stretch", on_select="rerun", key=key)
    except (AttributeError, TypeError):                  # an older Streamlit or Altair: plain chart, no click
        st.altair_chart(style_chart(chart), width="stretch")
        return []
    try:
        return list(event.selection.get(name) or [])
    except Exception:
        return []


TOP_YEAR_SQL = """
SELECT DISTINCT ON (start_year) start_year, title AS top_drama
FROM drama
WHERE rating IS NOT NULL AND votes >= 1000 AND start_year BETWEEN %s AND %s
ORDER BY start_year, rating DESC, votes DESC
"""

TOP_CELL_SQL = """
SELECT DISTINCT ON (d.start_year, g.name) d.start_year, g.name AS genre, d.title AS top_drama
FROM drama d
JOIN drama_genre dg ON dg.drama_id = d.drama_id
JOIN genre g        ON g.genre_id  = dg.genre_id
WHERE d.rating IS NOT NULL AND d.votes >= 1000 AND d.start_year BETWEEN %s AND %s
ORDER BY d.start_year, g.name, d.rating DESC, d.votes DESC
"""


def show_top_drama(year, genre=None, tag="Top drama", ctx="top"):
    """Card for the best rated drama of a year (and genre) - shown when a chart point is clicked."""
    sql = ("SELECT d.drama_id FROM drama d WHERE d.start_year = %s AND d.rating IS NOT NULL AND d.votes >= 1000 ")
    params = [int(year)]
    if genre:
        sql += ("AND EXISTS (SELECT 1 FROM drama_genre dg JOIN genre g ON g.genre_id = dg.genre_id "
                "WHERE dg.drama_id = d.drama_id AND g.name = %s) ")
        params.append(genre)
    row = run_query(sql + "ORDER BY d.rating DESC, d.votes DESC LIMIT 1", tuple(params))
    if row.empty:
        empty_state("No well-known drama here", "Pick another point on the chart.")
    else:
        show_drama_detail(row["drama_id"][0], tag, ctx)


@st.cache_data(ttl=3600, show_spinner=False)
def all_dramas():
    return run_query("""SELECT drama_id, title, start_year, rating, votes FROM drama
                        WHERE rating IS NOT NULL AND start_year IS NOT NULL AND votes IS NOT NULL""")


# ---------------------------------------------------------------------------
# Taste Card as a PNG picture (1080 x 1920, the size of an Instagram story)
# ---------------------------------------------------------------------------
@st.cache_data(ttl=86400, show_spinner=False)
def fetch_image_bytes(url):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=8) as resp:
        return resp.read()


def _font(size, kind="sans"):
    """Find a nice font on Windows, Mac or Linux; fall back to Pillow's built-in one."""
    from PIL import ImageFont
    names = {
        "serif": ["georgiab.ttf", "Georgia Bold.ttf", "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
                  "DejaVuSerif-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"],
        "bold":  ["seguisb.ttf", "segoeuib.ttf", "arialbd.ttf", "Arial Bold.ttf",
                  "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "DejaVuSans-Bold.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
        "sans":  ["segoeui.ttf", "arial.ttf", "Arial.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf",
                  "DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
    }[kind]
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _wrap(draw, text, font, max_w, max_lines):
    """Break text into lines that fit max_w (the last line ends with ... if the text is too long)."""
    words, lines, cur = str(text).split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if draw.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        while lines[-1] and draw.textlength(lines[-1] + "...", font=font) > max_w:
            lines[-1] = lines[-1][:-1]
        lines[-1] = lines[-1].rstrip() + "..."
    return lines


def _fit_font(draw, text, kind, max_w, start, minimum):
    size = start
    font = _font(size, kind)
    while size > minimum and draw.textlength(str(text), font=font) > max_w:
        size -= 2
        font = _font(size, kind)
    return font


def make_taste_png(badge, tagline, genre_names, avg, writer, lead, posters, theme):
    """Draw the Taste Card as a picture and return it as PNG bytes.
    posters is a list of (title, image bytes or None); theme holds the three genre colours."""
    import io
    import numpy as np
    from PIL import Image, ImageDraw
    W, H = 1080, 1920
    hexrgb = lambda h: tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))
    ca, cb, cc = hexrgb(theme["a"]), hexrgb(theme["b"]), hexrgb(theme["c"])

    # background: diagonal gradient in the genre colours, slightly darkened so white text stays readable
    yy, xx = np.mgrid[0:H, 0:W]
    t = np.clip(xx / W * 0.45 + yy / H * 0.55, 0, 1)
    A, B, C = np.array(ca, float), np.array(cb, float), np.array(cc, float)
    u1 = np.clip(t / 0.5, 0, 1)[..., None]
    u2 = np.clip((t - 0.5) / 0.5, 0, 1)[..., None]
    arr = np.where((t < 0.5)[..., None], A + (B - A) * u1, B + (C - B) * u2) * 0.80
    img = Image.fromarray(arr.astype("uint8"), "RGB").convert("RGBA")

    # white rounded panel in the middle
    panel = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(panel).rounded_rectangle((60, 250, W - 60, 1740), radius=56, fill=(255, 255, 255, 238))
    img = Image.alpha_composite(img, panel)
    d = ImageDraw.Draw(img)

    d.text((W // 2, 120), "KFLIX", font=_font(40, "bold"), fill=(255, 255, 255), anchor="mm")
    d.text((W // 2, 178), "YOUR K-DRAMA DNA", font=_font(30, "sans"), fill=(255, 255, 255), anchor="mm")

    dark, grey = (31, 21, 48), (96, 86, 118)
    y = 372
    title_font = _font(88, "serif")
    for line in _wrap(d, badge, title_font, 800, 3):
        d.text((W // 2, y), line, font=title_font, fill=dark, anchor="ma")
        y += 102
    y += 14
    tag_font = _font(38, "sans")
    for line in _wrap(d, tagline, tag_font, 780, 3):
        d.text((W // 2, y), line, font=tag_font, fill=grey, anchor="ma")
        y += 54
    y += 26

    # genre chips (they wrap to a second row when needed)
    chip_font = _font(32, "bold")
    chip_fill = tuple(int(v + (255 - v) * 0.82) for v in ca)
    chip_text = tuple(int(v * 0.65) for v in ca)
    rows, row, row_w = [], [], 0
    for g in genre_names[:5]:
        w = int(d.textlength(g, font=chip_font)) + 56
        if row and row_w + w + 16 > 800:
            rows.append((row, row_w))
            row, row_w = [], 0
        row.append((g, w))
        row_w += w + (16 if row_w else 0)
    if row:
        rows.append((row, row_w))
    for items, total in rows[:2]:
        x = (W - total) // 2
        for g, w in items:
            d.rounded_rectangle((x, y, x + w, y + 68), radius=34, fill=chip_fill)
            d.text((x + w // 2, y + 34), g, font=chip_font, fill=chip_text, anchor="mm")
            x += w + 16
        y += 84
    y += 30

    # posters
    pw, ph, gap = 280, 420, 28
    shown = posters[:3]
    x0 = (W - (len(shown) * pw + (len(shown) - 1) * gap)) // 2
    small = _font(26, "sans")
    for i, (title, data) in enumerate(shown):
        x = x0 + i * (pw + gap)
        pic = None
        if data:
            try:
                pic = Image.open(io.BytesIO(data)).convert("RGB")
                k = max(pw / pic.width, ph / pic.height)
                pic = pic.resize((int(pic.width * k) + 1, int(pic.height * k) + 1))
                left, top = (pic.width - pw) // 2, (pic.height - ph) // 2
                pic = pic.crop((left, top, left + pw, top + ph))
            except Exception:
                pic = None
        if pic is None:                                   # no poster: a coloured tile with the title
            pic = Image.new("RGB", (pw, ph), ca if i % 2 == 0 else cb)
            pd_ = ImageDraw.Draw(pic)
            ty = ph // 2 - 40
            for line in _wrap(pd_, title, _font(30, "bold"), pw - 40, 4):
                pd_.text((pw // 2, ty), line, font=_font(30, "bold"), fill=(255, 255, 255), anchor="ma")
                ty += 40
        mask = Image.new("L", (pw, ph), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, pw - 1, ph - 1), radius=26, fill=255)
        img.paste(pic, (x, y), mask)
        cap = _wrap(d, title, small, pw, 1)
        d.text((x + pw // 2, y + ph + 14), cap[0] if cap else "", font=small, fill=grey, anchor="ma")
    y += ph + 130

    # three numbers
    stats = [("Average rating", str(avg)), ("Favourite writer", writer or "unknown"), ("Favourite lead", lead or "unknown")]
    colw = 300
    sx0 = (W - 3 * colw) // 2
    for i, (label, value) in enumerate(stats):
        cx = sx0 + i * colw + colw // 2
        if len(str(value)) <= 9:                          # short value (a rating or a short name): one big line
            d.text((cx, y), str(value), font=_font(54, "bold"), fill=dark, anchor="mm")
        else:                                             # long name: two smaller lines
            f = _font(34, "bold")
            lines = _wrap(d, value, f, colw - 24, 2)
            ly = y - 20 * (len(lines) - 1)
            for line in lines:
                d.text((cx, ly), line, font=f, fill=dark, anchor="mm")
                ly += 40
        d.text((cx, y + 70), label, font=_font(28, "sans"), fill=grey, anchor="mm")

    d.text((W // 2, 1830), "Find your next drama on KFlix", font=_font(32, "sans"), fill=(255, 255, 255), anchor="mm")
    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG")
    return out.getvalue()


# ---------------------------------------------------------------------------
# Mood quiz: three questions, one perfect pick
# ---------------------------------------------------------------------------
QUIZ_MOODS = {
    "Cry my eyes out": ["Melodrama", "Romance", "Drama"],
    "Laugh out loud": ["Comedy", "Youth", "Family"],
    "Stay on the edge of my seat": ["Thriller", "Mystery", "Crime", "Horror"],
    "Escape to another world": ["Fantasy", "Sci-Fi", "Action", "History"],
}
QUIZ_LENGTH = {"Short and sweet (up to 12 episodes)": "<= 12",
               "Standard (13 to 16 episodes)": "BETWEEN 13 AND 16",
               "A long journey (17 episodes or more)": ">= 17"}
QUIZ_FAME = {"A famous hit everyone talks about": "d.votes >= 20000",
             "A hidden gem": "d.votes BETWEEN 500 AND 19999",
             "Surprise me": None}
QUIZ_ERA = {"Something classic (before 2015)": (None, 2014),
            "Something recent (2015 or later)": (2015, None),
            "I do not mind": (None, None)}


@st.cache_data(ttl=86400, show_spinner=False)
def episodes_column():
    """Name of the column that holds the number of episodes (None if the table has none)."""
    try:
        found = run_query("""SELECT column_name FROM information_schema.columns
                             WHERE table_schema = 'public' AND table_name = 'drama'
                               AND column_name IN ('episodes', 'num_episodes', 'episode_count',
                                                   'total_episodes', 'number_of_episodes')""")["column_name"].tolist()
    except Exception:
        return None
    for name in ("episodes", "num_episodes", "episode_count", "total_episodes", "number_of_episodes"):
        if name in found:
            return name
    return None


def quiz_pick(genres, era, fame_sql, length_sql, relax):
    """Best matches for the answers. relax 0 = all answers, 1 = ignore the era, 2 = also ignore length or fame,
    3 = only the mood."""
    col = synopsis_column()
    syn = f"d.{col}" if col else "NULL"
    where = ["d.rating IS NOT NULL", "d.votes >= 500",
             "EXISTS (SELECT 1 FROM drama_genre dg JOIN genre g ON g.genre_id = dg.genre_id "
             "WHERE dg.drama_id = d.drama_id AND g.name = ANY(%s))"]
    params = [list(genres)]
    if relax < 1:
        if era[0]:
            where.append("d.start_year >= %s")
            params.append(era[0])
        if era[1]:
            where.append("d.start_year <= %s")
            params.append(era[1])
    if relax < 2:
        if fame_sql:
            where.append(fame_sql)
        ecol = episodes_column()
        if length_sql and ecol:
            where.append(f"d.{ecol} {length_sql}")
    sql = f"""SELECT d.drama_id, d.title, d.start_year, d.rating, d.votes, d.poster_url,
                     {GENRES_SUB} AS genres, {syn} AS synopsis
              FROM drama d WHERE {' AND '.join(where)}
              ORDER BY (d.poster_url IS NULL), d.rating DESC, d.votes DESC LIMIT 6"""
    return run_query(sql, tuple(params))


def quiz_reset():
    for k in ("q1", "q2", "q2f", "q3"):
        st.session_state[k] = None


def mood_quiz_page():
    st.header("Mood quiz")
    st.caption("Three quick questions and we pick one perfect drama for tonight.")
    q1 = st.radio("1. Tonight I want to...", list(QUIZ_MOODS), index=None, key="q1")
    ecol = episodes_column()
    if ecol:
        q2 = st.radio("2. How long a commitment?", list(QUIZ_LENGTH), index=None, key="q2")
    else:
        q2 = st.radio("2. A famous hit or a hidden gem?", list(QUIZ_FAME), index=None, key="q2f")
    q3 = st.radio("3. Old or new?", list(QUIZ_ERA), index=None, key="q3")
    answered = sum(x is not None for x in (q1, q2, q3))
    st.progress(answered / 3, text=tf("{a} of 3 answered", a=answered))
    if answered < 3:
        return

    fame_sql = None if ecol else QUIZ_FAME[q2]
    length_sql = QUIZ_LENGTH[q2] if ecol else None
    df, relaxed = pd.DataFrame(), 0
    loading = st.empty()
    loading.markdown(skeleton_cards(5, "Matching your mood..."), unsafe_allow_html=True)
    try:
        for relaxed in range(4):
            df = quiz_pick(QUIZ_MOODS[q1], QUIZ_ERA[q3], fame_sql, length_sql, relaxed)
            if not df.empty:
                break
    finally:
        loading.empty()
    if df.empty:
        empty_state("No drama matches this mood", "Try different answers.")
        st.button("Start again", on_click=quiz_reset, key="quiz_again_empty")
        return

    top = df.iloc[0]
    mood_genres = [g.strip() for g in str(top["genres"]).split(",") if g.strip() in QUIZ_MOODS[q1]]
    fits = gn(mood_genres[0]) if mood_genres else t("great")
    reason = tf("You want to {m}, so we looked for {f} dramas. This one is rated {r} by {v} viewers.",
                m=t(q1) if is_ko() else q1.lower(), f=fits, r=f"{float(top['rating']):.1f}", v=f"{int(top['votes']):,}")
    notes = {1: t("We ignored the old-or-new answer to find a match."),
             2: t("We relaxed the length / fame answer to find a match."),
             3: t("No drama matched all your answers, so we kept only your mood.")}
    st.subheader("Your perfect pick for tonight")
    if has(top["poster_url"]):
        render_hero(top, "Picked for your mood")
    else:
        st.subheader(str(top["title"]))
    st.write(reason)
    if relaxed:
        st.caption(notes[relaxed])
    heart_button(top["drama_id"], "quiz", fav_ids())
    if len(df) > 1:
        st.subheader("Also great for tonight")
        shelf(df.iloc[1:])
    st.button("Start again", on_click=quiz_reset, key="quiz_again")


def empty_state(title, tip):
    """Friendly 'nothing here' card with a small sad face and a hint about what to do next."""
    import base64
    svg = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 54 54'>"
           "<circle cx='27' cy='27' r='24' fill='none' stroke='#9b6bff' stroke-width='3'/>"
           "<circle cx='19' cy='22' r='3' fill='#9b6bff'/><circle cx='35' cy='22' r='3' fill='#9b6bff'/>"
           "<path d='M17 38 Q27 29 37 38' fill='none' stroke='#9b6bff' stroke-width='3' stroke-linecap='round'/></svg>")
    uri = "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()
    st.markdown(f'<div class="kd-empty"><img src="{uri}" alt=""><div class="kd-empty-title">{html.escape(t(title))}</div>'
                f'<div class="kd-empty-tip">{html.escape(t(tip))}</div></div>', unsafe_allow_html=True)


def tick_html(message):
    """A green circle whose tick draws itself (animated SVG), with a message next to it."""
    import base64
    svg = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 52 52' width='52' height='52'>"
           "<style>@keyframes d{from{stroke-dashoffset:48}to{stroke-dashoffset:0}}"
           "@keyframes p{0%{transform:scale(.6);opacity:0}60%{transform:scale(1.12);opacity:1}100%{transform:scale(1)}}"
           ".c{transform-origin:26px 26px;animation:p .5s ease both}"
           ".t{stroke-dasharray:48;stroke-dashoffset:48;animation:d .45s .35s ease forwards}</style>"
           "<circle class='c' cx='26' cy='26' r='24' fill='#3fc99a'/>"
           "<path class='t' d='M15 27 l8 8 l15 -17' fill='none' stroke='#fff' stroke-width='5' "
           "stroke-linecap='round' stroke-linejoin='round'/></svg>")
    uri = "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()
    return f'<div class="kd-tick"><img src="{uri}" width="44" height="44" alt=""><div>{html.escape(t(message))}</div></div>'


@st.cache_data(ttl=3600, show_spinner=False)
def popular_genres():
    return run_query("""SELECT g.name FROM genre g
                        JOIN drama_genre dg ON dg.genre_id = g.genre_id
                        GROUP BY g.name ORDER BY COUNT(*) DESC, g.name LIMIT 10""")["name"].tolist()


def time_suggestion():
    """(greeting, line, genre) that fits the hour on the computer running the app."""
    from datetime import datetime
    h = datetime.now().hour
    if 5 <= h < 12:
        return "Good morning", "Start the day light. A comedy goes well with breakfast.", "Comedy"
    if 12 <= h < 17:
        return "Good afternoon", "A slow afternoon is made for a sweet romance.", "Romance"
    if 17 <= h < 22:
        return "Good evening", "Settle in for a proper drama night.", "Drama"
    return "Late night?", "Try a thriller, if you are brave enough.", "Thriller"


def set_mood(genre):
    st.session_state["mood_chip"] = genre
    st.session_state["other_genre"] = "(none)"


def welcome_section():
    greeting, line, genre = time_suggestion()
    who = st.session_state.get("username")
    hi = f"{t(greeting)}, {who}" if who and greeting != "Late night?" else t(greeting)
    st.markdown(f'<div class="kd-welcome"><div class="kd-hi">{html.escape(hi)}</div>'
                f'<div class="kd-sub">{html.escape(t(line))}</div></div>', unsafe_allow_html=True)
    try:
        if hasattr(st, "pills") and genre in popular_genres():
            st.button(tf("Show me {g} picks", g=gn(genre)), key="welcome_btn", on_click=set_mood, args=(genre,))
    except Exception:
        pass


def _py(value):
    """numpy numbers cannot go into SQL parameters; turn them into plain Python values."""
    return value.item() if hasattr(value, "item") else value


@st.cache_data(ttl=3600, show_spinner=False)
def search_index():
    """Every drama title and actor name as one searchable list: label -> (kind, id)."""
    items = {}
    for _, r in run_query("SELECT drama_id, title, start_year FROM drama ORDER BY title").iterrows():
        year = "" if pd.isna(r["start_year"]) else f" ({int(r['start_year'])})"
        label = f"{r['title']}{year}"
        if label in items:
            label = f"{label} [{r['drama_id']}]"
        items[label] = ("drama", _py(r["drama_id"]))
    for _, r in run_query("SELECT actor_id, name FROM actor ORDER BY name").iterrows():
        label = f"{r['name']}  (actor)"
        if label in items:
            label = f"{label} [{r['actor_id']}]"
        items[label] = ("actor", _py(r["actor_id"]))
    return items


def search_box():
    """Type a few letters of a drama or an actor; the list narrows as you type."""
    try:
        items = search_index()
    except Exception:
        return
    pick = st.selectbox("Search", list(items), index=None, key="search_pick", label_visibility="collapsed",
                        placeholder="Search a drama or an actor...")
    if pick is None:
        return
    kind, ident = items[pick]
    if kind == "drama":
        show_drama_detail(ident, "Search result", "search")
    else:
        df = run_query("""SELECT d.title, d.start_year, d.rating, d.poster_url
                          FROM drama d JOIN drama_lead dl ON dl.drama_id = d.drama_id
                          WHERE dl.actor_id = %s ORDER BY d.rating DESC NULLS LAST, d.title""", (ident,))
        name = pick.replace("  (actor)", "")
        if df.empty:
            empty_state(tf("No dramas found for {name}", name=name), "This actor has no lead role in the database yet.")
            return
        st.subheader(tf("Dramas with {name}", name=name))
        st.caption(tf("{n} drama(s) where {name} is a lead.", n=len(df), name=name))
        shelf(df)


def discover_page():
    st.header("Discover")
    welcome_section()
    search_box()
    hero_banner()
    trailer_player("disc")
    because_row()
    genres = run_query("SELECT name FROM genre ORDER BY name")["name"].tolist()

    default_mood = "Romance" if "Romance" in genres else genres[0]
    st.markdown("**What is your mood?**")
    if hasattr(st, "pills"):                              # clickable chips (newer Streamlit)
        popular = popular_genres()
        saved = st.session_state.get("kd_mood")
        if "mood_chip" not in st.session_state:             # first visit (or coming back): start on the saved mood
            if saved in popular:
                st.session_state["mood_chip"] = saved
            else:
                st.session_state["mood_chip"] = default_mood if default_mood in popular else popular[0]
        if saved and saved not in popular and saved in genres and "other_genre" not in st.session_state:
            st.session_state["other_genre"] = saved
        chip = st.pills("Mood", popular, selection_mode="single",
                        label_visibility="collapsed", key="mood_chip")
        other_genres = ["(none)"] + [g for g in genres if g not in popular]
    else:                                                 # older Streamlit: a normal dropdown
        chip, other_genres = None, None

    left, mid, right = st.columns([2, 2, 2])
    with left:
        if other_genres is not None:
            other = st.selectbox("Or another genre", other_genres, key="other_genre")
            mood = chip or default_mood if other == "(none)" else other
        else:
            mood = st.selectbox("What is your mood?", genres, index=genres.index(default_mood))
    with mid:
        level = st.radio("Who is watching?",
                         ["New to K-drama (famous ones)", "I watch a lot (hidden gems too)"])
    with right:
        min_rating = st.slider("Minimum rating", 5.0, 9.5, 8.0, 0.1)

    # beginners get popular dramas (many votes); fans also see less famous ones
    min_votes = 20000 if level.startswith("New") else 1000

    c1, c2 = st.columns([1, 5])
    surprise = c1.button("Surprise me")
    import random
    loading = st.empty()
    loading.markdown(skeleton_cards(1 if surprise else 10, t(random.choice(LOADING_LINES))), unsafe_allow_html=True)
    try:
        if surprise:
            df = run_query(PICKS_SQL.format(order="random()"), (min_rating, min_votes, mood, 1))
        else:
            df = run_query(PICKS_SQL.format(order="d.rating DESC, d.votes DESC"),
                           (min_rating, min_votes, mood, 24))
    finally:
        loading.empty()
    if surprise:
        st.subheader("Tonight's surprise")
    else:
        st.subheader(tf("Top picks for a {mood} mood", mood=gn(mood)))

    if df.empty:
        tips = []
        try:
            lower = max(5.0, round(min_rating - 1.0, 1))
            if lower < min_rating:
                n1 = len(run_query(PICKS_SQL.format(order="d.rating DESC, d.votes DESC"), (lower, min_votes, mood, 24)))
                if n1:
                    tips.append(tf("Try lowering the minimum rating to {r}: {n} drama(s) would match.", r=f"{lower:.1f}", n=n1))
            if min_votes > 1000:
                n2 = len(run_query(PICKS_SQL.format(order="d.rating DESC, d.votes DESC"), (min_rating, 1000, mood, 24)))
                if n2:
                    tips.append(tf("Or choose 'I watch a lot' to include hidden gems: {n} drama(s) would match.", n=n2))
        except Exception:
            pass
        empty_state(tf("Oh no, no {mood} drama matches these filters", mood=gn(mood)),
                    " ".join(tips) or "Try a lower minimum rating or another mood.")
    else:
        if surprise:
            st.balloons()
        if not synopsis_column():
            st.caption("Hover stories are off: the drama table has no story column (synopsis, description, overview or plot).")
        show_posters(df.head(10))
        if not surprise and len(df) > 10:
            st.subheader(tf("More {mood} to explore", mood=gn(mood)))
            shelf(df.iloc[10:])
    if not surprise:
        for label in SHELVES:
            named_shelf(label)
    st.caption("Behind this screen: query Q7 (3_questions.sql), a 2-join query with EXISTS for the genre.")


# ---------------------------------------------------------------------------
# Screen 2: Trends (rating heatmap and yearly trend)
# Queries behind it: Q8 (heatmap) and Q6 (yearly trend) in 3_questions.sql
# ---------------------------------------------------------------------------
HEATMAP_SQL = """
SELECT d.start_year,                                      -- row of the heatmap
       g.name                  AS genre,                  -- column of the heatmap
       COUNT(*)                AS dramas,                 -- how many dramas are behind the average
       ROUND(AVG(d.rating), 2) AS avg_rating              -- the colour of the cell
FROM drama d
JOIN drama_genre dg ON dg.drama_id = d.drama_id           -- join 1: drama -> its genres
JOIN genre g        ON g.genre_id  = dg.genre_id          -- join 2: genre id -> genre name
WHERE d.rating IS NOT NULL
  AND d.start_year BETWEEN %s AND %s                      -- chosen years
GROUP BY d.start_year, g.name
HAVING COUNT(*) >= %s                                     -- skip cells with too few dramas to trust
ORDER BY d.start_year, g.name
"""

YEARLY_SQL = """
SELECT start_year,                                        -- year the drama started
       COUNT(*)                AS dramas,                 -- rated dramas that started that year
       ROUND(AVG(rating), 2)   AS avg_rating              -- average IMDb rating
FROM drama
WHERE rating IS NOT NULL AND start_year BETWEEN %s AND %s
GROUP BY start_year
ORDER BY start_year
"""


def trends_page():
    st.header("Trends")
    st.caption("Behind this screen: Q6 (yearly average) and Q8 (year x genre heatmap) in 3_questions.sql.")
    years = st.slider("Years", 2000, 2025, (2010, 2025))
    min_dramas = st.slider("Minimum dramas behind each cell", 1, 10, 3)

    # --- yearly trend (Q6) ---
    yearly = run_query(YEARLY_SQL, years)
    st.subheader("Average rating by year")
    if yearly.empty:
        empty_state("No data for these years", "Widen the year range and try again.")
    else:
        yearly["avg_rating"] = yearly["avg_rating"].astype(float)
        try:
            yearly = yearly.merge(run_query(TOP_YEAR_SQL, years), on="start_year", how="left")
        except Exception:
            yearly["top_drama"] = None
        yearly["top_drama"] = yearly["top_drama"].fillna("n/a")
        line = (alt.Chart(yearly).mark_line(color="#ff5fa8", strokeWidth=3, point=alt.OverlayMarkDef(filled=True, size=80, color="#9b6bff"))
                .encode(x=alt.X("start_year:O", title="Year"),
                        y=alt.Y("avg_rating:Q", title="Average rating", scale=alt.Scale(zero=False)),
                        tooltip=["start_year", "dramas", "avg_rating", alt.Tooltip("top_drama", title="Top drama")]))
        clicked = chart_with_click(line, "trend_line", ["start_year"])
        if clicked:
            yr = int(float(clicked[0]["start_year"]))
            show_top_drama(yr, None, f"Top drama of {yr}", "yr")
        else:
            st.caption("Hover a point for that year's top drama. Click it to see the poster.")
        best = yearly.loc[yearly["avg_rating"].idxmax()]
        st.caption(tf("Best year in this range: {y} (average {a} over {n} dramas)",
                      y=int(best["start_year"]), a=f"{best['avg_rating']:.2f}", n=int(best["dramas"])))

    # --- heatmap (Q8) ---
    heat = run_query(HEATMAP_SQL, (years[0], years[1], min_dramas))
    st.subheader("Rating heatmap: year x genre")
    if heat.empty:
        empty_state("Not enough dramas in any cell", "Lower the minimum number of dramas per cell.")
    else:
        heat["avg_rating"] = heat["avg_rating"].astype(float)
        try:
            heat = heat.merge(run_query(TOP_CELL_SQL, (years[0], years[1])), on=["start_year", "genre"], how="left")
        except Exception:
            heat["top_drama"] = None
        heat["top_drama"] = heat["top_drama"].fillna("n/a")
        chart = (alt.Chart(heat).mark_rect()
                 .encode(x=alt.X("genre:N", title="Genre"),
                         y=alt.Y("start_year:O", title="Year"),
                         color=alt.Color("avg_rating:Q", title="Avg rating",
                                         scale=alt.Scale(domain=[6, 7, 8, 9], range=["#efe4ff", "#b79bff", "#ff6fb5", "#ff9a56"])),
                         tooltip=["start_year", "genre", "dramas", "avg_rating", alt.Tooltip("top_drama", title="Top drama")]))
        clicked = chart_with_click(chart, "trend_heat", ["start_year", "genre"])
        if clicked:
            yr, gn = int(float(clicked[0]["start_year"])), clicked[0]["genre"]
            show_top_drama(yr, gn, f"Top {gn.lower()} drama of {yr}", "cell")
        else:
            st.caption("Hover a cell for its top drama. Click it to see the poster.")
        top = heat.loc[heat["avg_rating"].idxmax()]
        st.caption(tf("Best cell: {g} dramas of {y} (average {a} over {n} dramas)",
                      g=t(top["genre"]), y=int(top["start_year"]), a=f"{top['avg_rating']:.2f}", n=int(top["dramas"])))

    # --- every drama as one dot ---
    st.subheader("Explore every drama")
    st.caption("Each dot is one drama (bigger dot = more votes). Hover for its name, click it to see its poster.")
    try:
        sub = all_dramas().copy()
        for c in ("rating", "votes", "start_year"):
            sub[c] = pd.to_numeric(sub[c], errors="coerce")
        sub = sub.dropna(subset=["rating", "votes", "start_year"])
        sub = sub[(sub["start_year"] >= years[0]) & (sub["start_year"] <= years[1])]
    except Exception:
        sub = pd.DataFrame()
    if sub.empty:
        empty_state("No dramas to draw", "Widen the year range above.")
    else:
        dots = (alt.Chart(sub).mark_circle(opacity=0.6)
                .encode(x=alt.X("start_year:Q", title="Year", axis=alt.Axis(format="d")),
                        y=alt.Y("rating:Q", title="Rating", scale=alt.Scale(zero=False)),
                        size=alt.Size("votes:Q", scale=alt.Scale(type="sqrt", range=[25, 500]), legend=None),
                        color=alt.Color("rating:Q", legend=None,
                                        scale=alt.Scale(domain=[6, 7, 8, 9], range=["#b79bff", "#9b6bff", "#ff6fb5", "#ff9a56"])),
                        tooltip=[alt.Tooltip("title", title="Drama"), alt.Tooltip("start_year", title="Year", format="d"),
                                 alt.Tooltip("rating", title="Rating"), alt.Tooltip("votes", title="Votes", format=",")]))
        clicked = chart_with_click(dots, "trend_dots", ["drama_id"])
        if clicked:
            show_drama_detail(clicked[0]["drama_id"], "You clicked", "dot")


# ---------------------------------------------------------------------------
# Screen 3: Connections (Six Degrees of K-Drama and writer-actor network)
# Queries behind it: Q9 (Six Degrees, recursive) and Q10 (network) in 3_questions.sql
# ---------------------------------------------------------------------------
SIX_DEGREES_SQL = """
WITH RECURSIVE edges AS (                                  -- two actors are linked if they are leads of the same drama
    SELECT l1.actor_id AS a, l2.actor_id AS b
    FROM drama_lead l1
    JOIN drama_lead l2 ON l2.drama_id = l1.drama_id AND l2.actor_id <> l1.actor_id
),
paths AS (
    SELECT e.b AS actor_id, ARRAY[s.actor_id, e.b] AS path, 1 AS degrees   -- degree 1: co-stars of the start actor
    FROM actor s
    JOIN edges e ON e.a = s.actor_id
    WHERE s.name = %s                                       -- the start actor
    UNION ALL
    SELECT e.b, p.path || e.b, p.degrees + 1                -- extend every path by one more co-star
    FROM paths p
    JOIN edges e ON e.a = p.actor_id
    WHERE e.b <> ALL (p.path)                               -- never visit the same actor twice
      AND p.degrees < %s                                    -- stop after the chosen number of steps
)
SELECT p.degrees, p.path
FROM paths p
JOIN actor t ON t.actor_id = p.actor_id
WHERE t.name = %s                                           -- the target actor
ORDER BY p.degrees
LIMIT 1
"""

WRITER_NETWORK_SQL = """
SELECT a.name AS actor,                                     -- lead actor
       COUNT(DISTINCT d.drama_id)  AS dramas,               -- dramas with this writer
       ROUND(AVG(d.rating), 2)     AS avg_rating            -- average rating of those dramas
FROM writer w
JOIN drama_writer dw ON dw.writer_id = w.writer_id          -- writer -> dramas
JOIN drama d         ON d.drama_id   = dw.drama_id
JOIN drama_lead dl   ON dl.drama_id  = d.drama_id           -- drama -> leads
JOIN actor a         ON a.actor_id   = dl.actor_id
WHERE w.name = %s
GROUP BY a.name
ORDER BY dramas DESC, avg_rating DESC NULLS LAST, a.name
LIMIT 15
"""

ACTOR_NETWORK_SQL = """
SELECT w.name AS writer,                                    -- writer of the actor's dramas
       COUNT(DISTINCT d.drama_id)  AS dramas,
       ROUND(AVG(d.rating), 2)     AS avg_rating
FROM actor a
JOIN drama_lead dl   ON dl.actor_id  = a.actor_id           -- actor -> dramas
JOIN drama d         ON d.drama_id   = dl.drama_id
JOIN drama_writer dw ON dw.drama_id  = d.drama_id           -- drama -> writers
JOIN writer w        ON w.writer_id  = dw.writer_id
WHERE a.name = %s
GROUP BY w.name
ORDER BY dramas DESC, avg_rating DESC NULLS LAST, w.name
LIMIT 15
"""


def six_degrees_tab():
    st.subheader("Six Degrees of K-Drama")
    st.caption("Two actors are linked if they were the leads of the same drama. "
               "How many steps connect them?")
    names = run_query("""SELECT DISTINCT a.name FROM actor a
                         JOIN drama_lead l1 ON l1.actor_id = a.actor_id
                         JOIN drama_lead l2 ON l2.drama_id = l1.drama_id AND l2.actor_id <> l1.actor_id
                         ORDER BY a.name""")["name"].tolist()
    c1, c2, c3 = st.columns(3)
    start = c1.selectbox("From", names, index=names.index("Hyun Bin") if "Hyun Bin" in names else 0)
    target = c2.selectbox("To", names, index=names.index("Lee Jong-suk") if "Lee Jong-suk" in names else 1)
    max_steps = c3.slider("Look up to this many steps", 2, 6, 6)

    if start == target:
        st.info("Choose two different actors.")
        return
    res = run_query(SIX_DEGREES_SQL, (start, max_steps, target))
    if res.empty:
        st.warning(tf("No connection found within {n} steps. They may belong to separate groups of actors.", n=max_steps))
        return
    path = [int(x) for x in res.loc[0, "path"]]
    degrees = int(res.loc[0, "degrees"])
    id_name = run_query("SELECT actor_id, name FROM actor WHERE actor_id = ANY(%s)", (path,))
    name_of = dict(zip(id_name["actor_id"], id_name["name"]))
    st.success(f"{degrees} step(s):  " + "  ->  ".join(name_of[i] for i in path))

    rows = []
    for a, b in zip(path, path[1:]):          # find one drama that links each pair
        link = run_query("""SELECT d.title, d.start_year
                            FROM drama_lead l1
                            JOIN drama_lead l2 ON l2.drama_id = l1.drama_id
                            JOIN drama d       ON d.drama_id  = l1.drama_id
                            WHERE l1.actor_id = %s AND l2.actor_id = %s
                            ORDER BY d.rating DESC NULLS LAST LIMIT 1""", (a, b))
        title = link.loc[0, "title"] if not link.empty else "?"
        rows.append({"Actor": name_of[a], "worked with": name_of[b], "in the drama": title})
    st.table(pd.DataFrame(rows))


def network_tab():
    st.subheader("Writer-actor network")
    mode = st.radio("Start from", ["A writer", "An actor"], horizontal=True)
    if mode == "A writer":
        names = run_query("""SELECT w.name FROM writer w
                             JOIN drama_writer dw ON dw.writer_id = w.writer_id
                             JOIN drama_lead dl   ON dl.drama_id  = dw.drama_id
                             GROUP BY w.name HAVING COUNT(DISTINCT dw.drama_id) >= 3
                             ORDER BY COUNT(DISTINCT dw.drama_id) DESC, w.name""")["name"].tolist()
        centre = st.selectbox("Writer", names)
        df = run_query(WRITER_NETWORK_SQL, (centre,))
        other = "actor"
    else:
        names = run_query("""SELECT a.name FROM actor a
                             JOIN drama_lead dl   ON dl.actor_id = a.actor_id
                             JOIN drama_writer dw ON dw.drama_id = dl.drama_id
                             GROUP BY a.name HAVING COUNT(DISTINCT dl.drama_id) >= 3
                             ORDER BY COUNT(DISTINCT dl.drama_id) DESC, a.name""")["name"].tolist()
        centre = st.selectbox("Actor", names)
        df = run_query(ACTOR_NETWORK_SQL, (centre,))
        other = "writer"

    if df.empty:
        empty_state("No connections found", "Try two other actors, or allow more steps.")
        return
    esc = lambda t: str(t).replace('"', '\\"')
    lines = ["digraph G {", "rankdir=LR;", 'node [fontname="Helvetica", fontcolor="#2b1a4a"];', 'edge [color="#ff6fb5", fontcolor="#9b6bff"];',
             f'"{esc(centre)}" [shape=box, style=filled, fillcolor="#c9b6ff"];']
    for _, r in df.iterrows():
        lines.append(f'"{esc(r[other])}" [shape=ellipse, style=filled, fillcolor="#ffb3d6"];')
        lines.append(f'"{esc(centre)}" -> "{esc(r[other])}" [label="{int(r["dramas"])} drama(s)"];')
    lines.append("}")
    st.graphviz_chart("\n".join(lines))
    df["avg_rating"] = df["avg_rating"].astype(float)
    st.dataframe(df, hide_index=True)


def connections_page():
    st.header("Connections")
    st.caption("Behind this screen: Q9 (Six Degrees, recursive WITH) and Q10 (writer-actor network).")
    tab1, tab2 = st.tabs(["Six Degrees", "Writer-actor network"])
    with tab1:
        six_degrees_tab()
    with tab2:
        network_tab()



# ---------------------------------------------------------------------------
# Screen: Find similar (type or pick a drama you like, get dramas like it)
# Query behind it: Q4 in 3_questions.sql (same writer or same lead), extended with shared genres
# ---------------------------------------------------------------------------
SIMILAR_SQL = """
SELECT * FROM (
    SELECT d.drama_id, d.title, d.start_year, d.rating, d.votes, d.poster_url,
           (SELECT STRING_AGG(DISTINCT w.name, ', ')                       -- writers shared with the chosen drama
            FROM drama_writer x
            JOIN drama_writer y ON y.writer_id = x.writer_id
            JOIN writer w       ON w.writer_id = x.writer_id
            WHERE x.drama_id = d.drama_id AND y.drama_id = %(given)s) AS shared_writers,
           (SELECT STRING_AGG(DISTINCT a.name, ', ')                       -- leads shared with the chosen drama
            FROM drama_lead x
            JOIN drama_lead y ON y.actor_id = x.actor_id
            JOIN actor a      ON a.actor_id = x.actor_id
            WHERE x.drama_id = d.drama_id AND y.drama_id = %(given)s) AS shared_leads,
           (SELECT COUNT(*)                                                -- genres shared with the chosen drama
            FROM drama_genre x
            JOIN drama_genre y ON y.genre_id = x.genre_id
            WHERE x.drama_id = d.drama_id AND y.drama_id = %(given)s) AS shared_genres
    FROM drama d
    WHERE d.drama_id <> %(given)s                                          -- do not suggest the drama itself
      AND d.rating >= %(min_rating)s
      AND d.votes  >= %(min_votes)s
) t
WHERE shared_writers IS NOT NULL OR shared_leads IS NOT NULL OR shared_genres >= 2
ORDER BY (CASE WHEN shared_writers IS NOT NULL THEN 3 ELSE 0 END)         -- same writer counts most...
       + (CASE WHEN shared_leads   IS NOT NULL THEN 2 ELSE 0 END)         -- ...then same lead...
       + shared_genres DESC,                                              -- ...then each shared genre
         rating DESC, votes DESC
LIMIT 10
"""


def show_similar(df, per_row=5):
    """Poster wall where every card also says WHY the drama was suggested."""
    favs = fav_ids()
    for start in range(0, len(df), per_row):
        cols = st.columns(per_row)
        for col, (_, row) in zip(cols, df.iloc[start:start + per_row].iterrows()):
            with col:
                if has(row["poster_url"]):
                    st.image(row["poster_url"], width="stretch")
                else:
                    poster_placeholder(row["title"])
                year = "" if pd.isna(row["start_year"]) else f" ({int(row['start_year'])})"
                st.markdown(f"**{row['title']}**{year}")
                st.markdown(rating_badge(row["rating"], row["votes"]) + "<br>" + stars(row["rating"]), unsafe_allow_html=True)
                reasons = []
                if has(row["shared_writers"]):
                    reasons.append(f"Same writer: {row['shared_writers']}")
                if has(row["shared_leads"]):
                    reasons.append(f"Same lead: {row['shared_leads']}")
                if has(row["shared_genres"]):
                    reasons.append(f"{int(row['shared_genres'])} shared genre(s)")
                st.caption(" | ".join(reasons))
                trailer_button(row["title"], row["start_year"], "sim")
                heart_button(row.get("drama_id"), "sim", favs)


def find_similar_page():
    st.header("Find similar")
    trailer_player("sim")
    st.caption("Pick a drama you liked. We suggest dramas with the same writer, "
               "the same lead actor or the same genres, and tell you why.")
    dramas = run_query("SELECT drama_id, title, start_year FROM drama ORDER BY title, start_year")
    labels = []
    for _, r in dramas.iterrows():
        year = "" if pd.isna(r["start_year"]) else f" ({int(r['start_year'])})"
        labels.append(f"{r['title']}{year}")
    seen = {}
    for i, lab in enumerate(labels):                      # keep labels unique if two dramas look the same
        seen[lab] = seen.get(lab, 0) + 1
        if seen[lab] > 1:
            labels[i] = f"{lab} [{dramas.loc[i, 'drama_id']}]"
    default = labels.index("Crash Landing on You (2019)") if "Crash Landing on You (2019)" in labels else 0

    choice = st.selectbox("Type or pick a drama", labels, index=default)
    c1, c2 = st.columns(2)
    min_rating = c1.slider("Suggest only dramas rated at least", 5.0, 9.0, 7.0, 0.1)
    min_votes = c2.select_slider("...with at least this many votes", options=[0, 100, 1000, 5000, 20000], value=1000)

    given = dramas.loc[labels.index(choice), "drama_id"]
    df = run_query(SIMILAR_SQL, {"given": given, "min_rating": min_rating, "min_votes": min_votes})
    st.subheader("You may also like")
    if df.empty:
        empty_state("No similar drama found", "Try a lower minimum rating or fewer votes.")
    else:
        show_similar(df)


# ---------------------------------------------------------------------------
# Screen: Taste Card (pick 3 favourite dramas, get your K-drama DNA card)
# Queries behind it: genre mix, average rating, favourite writer and lead (3_questions.sql, Q11)
# ---------------------------------------------------------------------------
BADGES = {"Romance": "The Hopeless Romantic", "Thriller": "The Thrill-Seeker", "Comedy": "The Laugh-Seeker",
          "Fantasy": "The Dreamer", "Action": "The Action Fan", "Horror": "The Night Owl",
          "Mystery": "The Detective", "History": "The History Buff", "Crime": "The Case Solver",
          "Family": "The Family Viewer", "Music": "The Music Lover", "Sci-Fi": "The Futurist"}


TAGLINES = {"Romance": "You believe in slow burns, rain scenes and perfect confessions.",
            "Thriller": "You like your heart rate high and your plot twists higher.",
            "Comedy": "Life is better with a good laugh, and a better sidekick.",
            "Fantasy": "Give you a goblin, a time loop or a nine-tailed fox and you are happy.",
            "Action": "Fast fights, faster plots. You never skip the intro.",
            "Horror": "You watch with the lights off and the blanket on.",
            "Mystery": "You solved the case before the detective did.",
            "History": "Palaces, politics and gorgeous hanbok. You are here for all of it.",
            "Crime": "You trust no one until the final episode.",
            "Family": "You want warm homes, big meals and happy tears."}


def taste_card_page():
    st.header("Your K-drama Taste Card")
    trailer_player("taste")
    st.caption("Pick three dramas you love, or use your favourites. We turn them into your K-drama DNA.")
    source = st.radio("Build my card from", ["Three dramas I pick", "My favourites"], horizontal=True, key="taste_source")
    if source == "My favourites":
        uid = st.session_state.get("user_id")
        if uid is None:
            empty_state("Sign in first", "Open My list, sign in with a username, then save some favourites.")
            return
        ensure_favorite_table()
        try:
            fav_df = run_query("SELECT drama_id FROM favorite WHERE user_id = %s ORDER BY added_on DESC", (uid,))
        except Exception:
            fav_df = pd.DataFrame({"drama_id": []})
        ids = [_py(i) for i in fav_df["drama_id"].tolist()][:9]
        if len(ids) < 3:
            empty_state("Not enough favourites yet",
                        tf("You have {n}. Save at least 3 dramas with the heart button, then come back.", n=len(ids)))
            return
        st.caption(tf("Using your {n} most recent favourites.", n=len(ids)))
    else:
        dramas = run_query("SELECT drama_id, title, start_year FROM drama ORDER BY title, start_year")
        labels = []
        for _, r in dramas.iterrows():
            year = "" if pd.isna(r["start_year"]) else f" ({int(r['start_year'])})"
            labels.append(f"{r['title']}{year}")
        seen = {}
        for i, lab in enumerate(labels):
            seen[lab] = seen.get(lab, 0) + 1
            if seen[lab] > 1:
                labels[i] = f"{lab} [{dramas.loc[i, 'drama_id']}]"
        defaults = [x for x in ["Crash Landing on You (2019)", "Squid Game (2021)", "Kingdom (2019)"] if x in labels]
        picks = st.multiselect("Your 3 favourite dramas", labels, default=defaults, max_selections=3)
        if len(picks) < 3:
            empty_state("Pick three dramas", "Choose exactly three dramas to see your card.")
            return
        ids = [dramas.loc[labels.index(x), "drama_id"] for x in picks]

    info = run_query("SELECT title, start_year, rating, poster_url FROM drama WHERE drama_id = ANY(%s)", (ids,))
    genres = run_query("""SELECT g.name AS genre, COUNT(*) AS how_many                  -- genre mix of the picks
                          FROM drama_genre dg JOIN genre g ON g.genre_id = dg.genre_id
                          WHERE dg.drama_id = ANY(%s)
                          GROUP BY g.name ORDER BY how_many DESC, g.name""", (ids,))
    writer = run_query("""SELECT w.name, COUNT(*) AS n                                   -- most frequent writer
                          FROM drama_writer dw JOIN writer w ON w.writer_id = dw.writer_id
                          WHERE dw.drama_id = ANY(%s) GROUP BY w.name ORDER BY n DESC, w.name LIMIT 1""", (ids,))
    lead = run_query("""SELECT a.name, COUNT(*) AS n                                     -- most frequent lead actor
                        FROM drama_lead dl JOIN actor a ON a.actor_id = dl.actor_id
                        WHERE dl.drama_id = ANY(%s) GROUP BY a.name ORDER BY n DESC, a.name LIMIT 1""", (ids,))

    specific = [g for g in genres["genre"] if g != "Drama"]
    top = specific[0] if specific else (genres["genre"][0] if not genres.empty else "Drama")
    badge = BADGES.get(top, f"The {top} Fan")
    ratings = [float(x) for x in info["rating"] if has(x)]
    avg = f"{sum(ratings) / len(ratings):.1f}" if ratings else "n/a"

    tagline = TAGLINES.get(top, "Your favourites say a lot about you.")
    top_chips = genre_chips(", ".join(genres["genre"].tolist()), 5)
    with st.container(border=True):
        st.markdown(
            '<div class="kd-taste"><div class="kd-taste-in">'
            '<div class="kd-taste-tag">{t("Your K-drama DNA")}</div>'
            f'<div class="kd-taste-title">{html.escape(badge)}</div>'
            f'<div class="kd-taste-line">{html.escape(tagline)}</div>{top_chips}'
            '</div></div>', unsafe_allow_html=True)
        shown_info = info.head(6)
        for start in range(0, len(shown_info), 3):
            cols = st.columns(3)
            for col, (_, r) in zip(cols, shown_info.iloc[start:start + 3].iterrows()):
                with col:
                    if has(r["poster_url"]):
                        st.image(r["poster_url"], width="stretch")
                    st.markdown(f"**{r['title']}**")
                    trailer_button(r["title"], None, "taste")
        m1, m2, m3 = st.columns(3)
        m1.metric("Average rating", avg)
        m2.metric("Favourite writer", writer["name"][0] if not writer.empty else "unknown")
        m3.metric("Favourite lead", lead["name"][0] if not lead.empty else "unknown")
        if not genres.empty:
            chart = (alt.Chart(genres).mark_bar(color="#ff6fb5", cornerRadiusEnd=6)
                     .encode(x=alt.X("how_many:Q", title="Dramas", axis=alt.Axis(tickMinStep=1)),
                             y=alt.Y("genre:N", sort="-x", title=None),
                             tooltip=["genre", "how_many"]))
            st.altair_chart(style_chart(chart), width="stretch")

        # ---- the card as a picture to download and share ----
        st.subheader("Share your card")
        try:
            posters = []
            for _, r in info.head(3).iterrows():
                data = None
                if has(r["poster_url"]):
                    try:
                        data = fetch_image_bytes(str(r["poster_url"]))
                    except Exception:
                        data = None
                posters.append((str(r["title"]), data))
            png = make_taste_png(badge, tagline, genres["genre"].tolist(), avg,
                                 writer["name"][0] if not writer.empty else None,
                                 lead["name"][0] if not lead.empty else None,
                                 posters, GENRE_THEMES.get(top, DEFAULT_THEME))
        except Exception as e:
            png = None
            st.caption(f"Could not draw the picture ({e}).")
        if png:
            p1, p2 = st.columns([1, 2])
            p1.image(png, width="stretch")
            p2.write("Save your card as a picture (1080 x 1920, story size) and send it to a friend.")
            p2.download_button("Download my Taste Card (PNG)", png, file_name="kflix_taste_card.png",
                               mime="image/png", key="taste_png")


# ---------------------------------------------------------------------------
# Screen: Data stories (four questions answered from the data)
# Queries behind it: Q12 to Q15 (3_questions.sql)
# ---------------------------------------------------------------------------
FAME_SQL = """
SELECT CASE WHEN votes < 1000  THEN '1) under 1K votes'
            WHEN votes < 10000 THEN '2) 1K to 10K'
            WHEN votes < 50000 THEN '3) 10K to 50K'
            ELSE '4) 50K or more' END      AS fame,                -- how famous the drama is
       COUNT(*)                            AS dramas,
       ROUND(AVG(rating), 2)               AS avg_rating
FROM drama
WHERE rating IS NOT NULL AND votes IS NOT NULL
GROUP BY 1
ORDER BY 1
"""

CORR_SQL = "SELECT ROUND(CORR(rating, LN(votes))::numeric, 3) AS r FROM drama WHERE rating IS NOT NULL AND votes > 0"

SLUMP_SQL = """
WITH ordered AS (                                              -- number each writer's dramas by year
    SELECT dw.writer_id, d.title, d.rating,
           ROW_NUMBER() OVER (PARTITION BY dw.writer_id ORDER BY d.start_year, d.drama_id) AS rn
    FROM drama_writer dw
    JOIN drama d ON d.drama_id = dw.drama_id
    WHERE d.rating IS NOT NULL AND d.start_year IS NOT NULL
)
SELECT w.name AS writer, f.title AS first_drama, f.rating AS first_rating,
       s.title AS second_drama, s.rating AS second_rating,
       ROUND(s.rating - f.rating, 1) AS change
FROM ordered f
JOIN ordered s ON s.writer_id = f.writer_id AND f.rn = 1 AND s.rn = 2     -- first and second drama
JOIN writer w  ON w.writer_id = f.writer_id
"""

GEMS_SQL = """
SELECT title, start_year, rating, votes FROM drama
WHERE rating >= 8.5 AND votes BETWEEN 100 AND 1999             -- loved by few, but enough votes to trust
ORDER BY rating DESC, votes DESC LIMIT 10
"""

GUILTY_SQL = """
SELECT title, start_year, rating, votes FROM drama
WHERE votes >= 50000 AND rating < 7.0                          -- watched by many, rated low
ORDER BY votes DESC LIMIT 10
"""


def stories_page():
    st.header("Data stories")
    st.caption("Four questions, answered from the database (queries Q12 to Q15 in 3_questions.sql).")

    st.subheader("1. Does fame change the rating?")
    fame = run_query(FAME_SQL)
    fame["avg_rating"] = fame["avg_rating"].astype(float)
    bars = (alt.Chart(fame).mark_bar(color="#9b6bff", cornerRadiusTopLeft=6, cornerRadiusTopRight=6)
            .encode(x=alt.X("fame:N", title="How many people voted"),
                    y=alt.Y("avg_rating:Q", title="Average rating", scale=alt.Scale(zero=False)),
                    tooltip=["fame", "dramas", "avg_rating"]))
    st.altair_chart(style_chart(bars), width="stretch")
    r = run_query(CORR_SQL)["r"][0]
    st.caption(tf("Correlation between rating and log(votes): {r}. Closer to 1 means more famous dramas tend to be rated higher.",
                  r=f"{float(r):.3f}"))

    st.subheader("2. Does a writer's second drama do worse than the first?")
    slump = run_query(SLUMP_SQL)
    slump["change"] = slump["change"].astype(float)
    lower = (slump["change"] < 0).mean() * 100
    st.write(tf("Writers with at least two rated dramas: {n}. Average change from first to second: {c} rating points. Second drama rated lower for {p}% of writers.",
                n=len(slump), c=f"{slump['change'].mean():+.2f}", p=f"{lower:.0f}"))
    st.caption("Biggest drops:")
    st.dataframe(slump.sort_values("change").head(8), hide_index=True)

    c1, c2 = st.columns(2)
    with c1:
        st.subheader("3. Hidden gems")
        st.caption("Rated 8.5 or more, with 100 to 1,999 votes.")
        st.dataframe(run_query(GEMS_SQL), hide_index=True)
    with c2:
        st.subheader("4. Guilty pleasures")
        st.caption("Watched by 50,000 or more people, but rated below 7.")
        st.dataframe(run_query(GUILTY_SQL), hide_index=True)


# ---------------------------------------------------------------------------
# Screen: My list (username, watchlist, watched dramas with your own rating, recommendations)
# Tables: app_user, watchlist, user_rating. Queries behind it: Q16 and Q17 (3_questions.sql)
# ---------------------------------------------------------------------------
RECOMMEND_SQL = """
WITH liked AS (                                            -- dramas this user rated 7 or more
    SELECT drama_id FROM user_rating WHERE user_id = %(uid)s AND my_rating >= 7
),
seen AS (                                                  -- dramas already watched or on the watchlist
    SELECT drama_id FROM user_rating WHERE user_id = %(uid)s
    UNION
    SELECT drama_id FROM watchlist   WHERE user_id = %(uid)s
),
w_score AS (                                               -- writers shared with liked dramas
    SELECT w2.drama_id, COUNT(DISTINCT w1.writer_id) AS n
    FROM liked l
    JOIN drama_writer w1 ON w1.drama_id  = l.drama_id
    JOIN drama_writer w2 ON w2.writer_id = w1.writer_id
    GROUP BY w2.drama_id
),
l_score AS (                                               -- lead actors shared with liked dramas
    SELECT l2.drama_id, COUNT(DISTINCT l1.actor_id) AS n
    FROM liked l
    JOIN drama_lead l1 ON l1.drama_id = l.drama_id
    JOIN drama_lead l2 ON l2.actor_id = l1.actor_id
    GROUP BY l2.drama_id
),
g_score AS (                                               -- genres shared with liked dramas
    SELECT g2.drama_id, COUNT(DISTINCT g1.genre_id) AS n
    FROM liked l
    JOIN drama_genre g1 ON g1.drama_id = l.drama_id
    JOIN drama_genre g2 ON g2.genre_id = g1.genre_id
    GROUP BY g2.drama_id
)
SELECT * FROM (
    SELECT d.drama_id, d.title, d.start_year, d.rating, d.votes, d.poster_url,
           COALESCE(w.n, 0) AS shared_writers,
           COALESCE(l.n, 0) AS shared_leads,
           COALESCE(g.n, 0) AS shared_genres,
           3 * COALESCE(w.n, 0) + 2 * COALESCE(l.n, 0) + COALESCE(g.n, 0) AS score   -- writer 3, lead 2, genre 1
    FROM drama d
    LEFT JOIN w_score w ON w.drama_id = d.drama_id
    LEFT JOIN l_score l ON l.drama_id = d.drama_id
    LEFT JOIN g_score g ON g.drama_id = d.drama_id
    WHERE d.drama_id NOT IN (SELECT drama_id FROM seen)    -- never suggest what the user already knows
      AND d.rating >= %(min_rating)s
      AND d.votes  >= 1000
) t
WHERE score > 0
ORDER BY score DESC, rating DESC, votes DESC
LIMIT 10
"""


def drama_choices():
    """All dramas as 'Title (year)' labels (made unique) with their ids."""
    dramas = run_query("SELECT drama_id, title, start_year FROM drama ORDER BY title, start_year")
    labels, seen = [], {}
    for _, r in dramas.iterrows():
        year = "" if pd.isna(r["start_year"]) else f" ({int(r['start_year'])})"
        lab = f"{r['title']}{year}"
        seen[lab] = seen.get(lab, 0) + 1
        labels.append(lab if seen[lab] == 1 else f"{lab} [{r['drama_id']}]")
    return dict(zip(labels, dramas["drama_id"]))


def my_list_page():
    st.header("My list")
    st.caption("Only a username is stored (no personal data). Save dramas, rate the ones you watched, "
               "and get suggestions based on what you liked.")

    name = st.text_input("Your username", value=st.session_state.get("username", ""))
    if st.button("Sign in / create"):
        name = name.strip()
        if not name:
            st.warning("Type a username first.")
        else:
            run_command("INSERT INTO app_user (username) VALUES (%s) ON CONFLICT (username) DO NOTHING", (name,))
            row = run_query("SELECT user_id FROM app_user WHERE username = %s", (name,))
            st.session_state["user_id"] = int(row["user_id"][0])
            st.session_state["username"] = name
    if "user_id" not in st.session_state:
        st.info("Sign in with any username to start your list.")
        return
    uid = st.session_state["user_id"]
    st.success(tf("Signed in as {u}", u=st.session_state["username"]))

    choices = drama_choices()
    tab1, tab2, tab3, tab4, tab5 = st.tabs(["Watchlist", "Watched and my ratings", "Recommended for you", "Favourites", "Badges"])
    with tab5:
        badges_tab(uid)

    # ---------------- watchlist ----------------
    with tab1:
        pick = st.selectbox("Add a drama to your watchlist", list(choices), key="wl_pick")
        added = st.button("Add to watchlist")
        if added:
            run_command("INSERT INTO watchlist (user_id, drama_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                        (uid, choices[pick]))
            st.toast("Added to your watchlist")
        wl = run_query("""SELECT d.drama_id, d.title, d.start_year, d.rating, d.poster_url, w.added_on
                          FROM watchlist w JOIN drama d ON d.drama_id = w.drama_id
                          WHERE w.user_id = %s ORDER BY w.added_on DESC, d.title""", (uid,))
        goal = 10
        st.progress(min(len(wl) / goal, 1.0), text=f"Watchlist goal: {len(wl)} of {goal} dramas")
        if added and len(wl) == goal:
            st.balloons()
            st.success("Ten dramas on your list. Time to press play!")
        done = st.session_state.pop("just_watched", None)
        if done:
            st.markdown(tick_html(tf("Marked as watched: {t}", t=done)), unsafe_allow_html=True)
        if wl.empty:
            empty_state("Your watchlist is empty", "Add a drama above to start your list.")
        else:
            target = st.session_state.get("rate_target")
            if target is not None and target in wl["drama_id"].tolist():
                trow = wl[wl["drama_id"] == target].iloc[0]
                with st.container(border=True):
                    st.markdown(tf("**How was {t}?**", t=trow["title"]))
                    my = st.slider("Your rating", 0.0, 10.0, 8.0, 0.5, key="wl_rating")
                    s1, s2 = st.columns(2)
                    if s1.button("Save and mark as watched", key="wl_save"):
                        run_command("""INSERT INTO user_rating (user_id, drama_id, my_rating) VALUES (%s, %s, %s)
                                       ON CONFLICT (user_id, drama_id) DO UPDATE SET my_rating = EXCLUDED.my_rating""",
                                    (uid, target, my))
                        run_command("DELETE FROM watchlist WHERE user_id = %s AND drama_id = %s", (uid, target))
                        st.session_state.pop("rate_target", None)
                        st.session_state["just_watched"] = str(trow["title"])
                        st.rerun()
                    if s2.button("Cancel", key="wl_cancel"):
                        st.session_state.pop("rate_target", None)
                        st.rerun()
            for start in range(0, len(wl), 5):
                cols = st.columns(5)
                for col, (_, r) in zip(cols, wl.iloc[start:start + 5].iterrows()):
                    with col:
                        if has(r["poster_url"]):
                            st.image(r["poster_url"], width="stretch")
                        else:
                            poster_placeholder(r["title"])
                        year = "" if pd.isna(r["start_year"]) else f" ({int(r['start_year'])})"
                        st.markdown(f"**{r['title']}**{year}")
                        st.markdown(stars(r["rating"]), unsafe_allow_html=True)
                        if has(r["added_on"]):
                            st.caption(tf("Added {d}", d=str(r["added_on"])[:10]))
                        c_a, c_b = st.columns(2)
                        if c_a.button("Watched", key=f"wd_{r['drama_id']}"):
                            st.session_state["rate_target"] = r["drama_id"]
                            st.rerun()
                        if c_b.button("Remove", key=f"rm_{r['drama_id']}"):
                            run_command("DELETE FROM watchlist WHERE user_id = %s AND drama_id = %s", (uid, r["drama_id"]))
                            st.rerun()
            st.download_button("Download my watchlist (CSV)",
                               wl.drop(columns=["drama_id", "poster_url"]).to_csv(index=False).encode("utf-8"),
                               file_name="my_watchlist.csv", mime="text/csv")

    # ---------------- watched and my ratings ----------------
    with tab2:
        pick2 = st.selectbox("A drama you watched", list(choices), key="seen_pick")
        my2 = st.slider("Your rating", 0.0, 10.0, 8.0, 0.5, key="seen_rating")
        if st.button("Save my rating"):
            run_command("""INSERT INTO user_rating (user_id, drama_id, my_rating) VALUES (%s, %s, %s)
                           ON CONFLICT (user_id, drama_id) DO UPDATE SET my_rating = EXCLUDED.my_rating""",
                        (uid, choices[pick2], my2))
            run_command("DELETE FROM watchlist WHERE user_id = %s AND drama_id = %s", (uid, choices[pick2]))
            st.rerun()
        seen_df = run_query("""SELECT d.title, d.start_year, ur.my_rating, d.rating AS imdb_rating,
                                      ROUND(ur.my_rating - d.rating, 1) AS you_minus_imdb
                               FROM user_rating ur JOIN drama d ON d.drama_id = ur.drama_id
                               WHERE ur.user_id = %s ORDER BY ur.my_rating DESC, d.title""", (uid,))
        if seen_df.empty:
            empty_state("No ratings yet", "Pick a drama you watched and save your rating.")
        else:
            st.dataframe(seen_df, hide_index=True)

    # ---------------- recommendations ----------------
    with tab3:
        liked = run_query("SELECT COUNT(*) AS n FROM user_rating WHERE user_id = %s AND my_rating >= 7", (uid,))
        if int(liked["n"][0]) == 0:
            empty_state("No suggestions yet", "Rate at least one drama 7 or higher in the previous tab to unlock them.")
        else:
            min_rating = st.slider("Suggest only dramas rated at least (IMDb)", 5.0, 9.0, 7.0, 0.1, key="rec_min")
            recs = run_query(RECOMMEND_SQL, {"uid": uid, "min_rating": min_rating})
            if recs.empty:
                empty_state("No suggestion with this filter", "Try a lower minimum rating.")
            else:
                trailer_player("rec")
                for start in range(0, len(recs), 5):
                    cols = st.columns(5)
                    for col, (_, r) in zip(cols, recs.iloc[start:start + 5].iterrows()):
                        with col:
                            if has(r["poster_url"]):
                                st.image(r["poster_url"], width="stretch")
                            year = "" if pd.isna(r["start_year"]) else f" ({int(r['start_year'])})"
                            st.markdown(f"**{r['title']}**{year}")
                            st.caption(tf("IMDb {r} | {v} votes", r=r["rating"], v=f"{int(r['votes']):,}"))
                            why = []
                            if int(r["shared_writers"]):
                                why.append("same writer as a drama you liked")
                            if int(r["shared_leads"]):
                                why.append("same lead as a drama you liked")
                            if int(r["shared_genres"]):
                                why.append(f"{int(r['shared_genres'])} genre(s) you like")
                            st.caption(" | ".join(why))
                            trailer_button(r["title"], r["start_year"], "rec")

    # ---------------- favourites ----------------
    with tab4:
        if not ensure_favorite_table():
            st.warning("The favourite table could not be created. Ask the database owner to allow CREATE TABLE.")
        else:
            pick_f = st.selectbox("Add a drama to your favourites", list(choices), key="fav_pick")
            if st.button("Add to favourites", key="fav_add"):
                toggle_fav(_py(choices[pick_f]), False)
                st.rerun()
            fav_df = run_query("""SELECT d.drama_id, d.title, d.start_year, d.rating, d.poster_url, f.added_on
                                  FROM favorite f JOIN drama d ON d.drama_id = f.drama_id
                                  WHERE f.user_id = %s ORDER BY f.added_on DESC, d.title""", (uid,))
            if fav_df.empty:
                empty_state("No favourites yet", "Tap the heart on any poster in Discover, or add one above.")
            else:
                st.caption(tf("{n} favourite(s). Open the Taste Card screen and choose 'My favourites' to turn them into a shareable picture.",
                              n=len(fav_df)))
                for start in range(0, len(fav_df), 5):
                    cols = st.columns(5)
                    for col, (_, r) in zip(cols, fav_df.iloc[start:start + 5].iterrows()):
                        with col:
                            if has(r["poster_url"]):
                                st.image(r["poster_url"], width="stretch")
                            else:
                                poster_placeholder(r["title"])
                            year = "" if pd.isna(r["start_year"]) else f" ({int(r['start_year'])})"
                            st.markdown(f"**{r['title']}**{year}")
                            st.markdown(stars(r["rating"]), unsafe_allow_html=True)
                            st.button("♥ Saved", key=f"fv_{r['drama_id']}", on_click=toggle_fav,
                                      args=(_py(r["drama_id"]), True))

# ---------------------------------------------------------------------------
# Screen: Ask the data (no AI, no key, free)
# Pick a question, fill in the blanks, and see the SQL and the answer.
# ---------------------------------------------------------------------------
ASK_QUESTIONS = {
    "Best dramas of a genre": """
SELECT d.title, d.start_year, d.rating, d.votes
FROM drama d
JOIN drama_genre dg ON dg.drama_id = d.drama_id            -- join 1: drama -> its genres
JOIN genre g        ON g.genre_id  = dg.genre_id           -- join 2: genre id -> name
WHERE g.name = %(genre)s
  AND d.start_year >= %(year)s
  AND d.votes >= %(votes)s
  AND d.rating IS NOT NULL
ORDER BY d.rating DESC, d.votes DESC
LIMIT 15
""",
    "Dramas of a writer": """
SELECT d.title, d.start_year, d.rating, d.votes
FROM writer w
JOIN drama_writer dw ON dw.writer_id = w.writer_id         -- join 1: writer -> dramas
JOIN drama d         ON d.drama_id   = dw.drama_id         -- join 2: drama details
WHERE w.name = %(writer)s
ORDER BY d.start_year
""",
    "Best writers by average rating": """
SELECT w.name AS writer,
       COUNT(*)                AS dramas,
       ROUND(AVG(d.rating), 2) AS avg_rating
FROM writer w
JOIN drama_writer dw ON dw.writer_id = w.writer_id
JOIN drama d         ON d.drama_id   = dw.drama_id
WHERE d.rating IS NOT NULL
GROUP BY w.writer_id, w.name
HAVING COUNT(*) >= %(min_dramas)s                          -- enough dramas to trust the average
ORDER BY avg_rating DESC, dramas DESC
LIMIT 15
""",
    "Dramas of an actor (as a lead)": """
SELECT d.title, d.start_year, d.rating, dl.lead_order
FROM actor a
JOIN drama_lead dl ON dl.actor_id = a.actor_id
JOIN drama d       ON d.drama_id  = dl.drama_id
WHERE a.name = %(actor)s
ORDER BY d.start_year
""",
    "Who worked with this actor?": """
SELECT a2.name AS co_lead, COUNT(*) AS dramas_together,
       ROUND(AVG(d.rating), 2) AS avg_rating
FROM actor a1
JOIN drama_lead l1 ON l1.actor_id = a1.actor_id
JOIN drama_lead l2 ON l2.drama_id = l1.drama_id AND l2.actor_id <> l1.actor_id
JOIN actor a2      ON a2.actor_id = l2.actor_id
JOIN drama d       ON d.drama_id  = l1.drama_id
WHERE a1.name = %(actor)s
GROUP BY a2.actor_id, a2.name
ORDER BY dramas_together DESC, avg_rating DESC
LIMIT 15
""",
    "Directors with the most dramas": """
SELECT dr.name AS director, COUNT(*) AS dramas,
       ROUND(AVG(d.rating), 2) AS avg_rating
FROM director dr
JOIN drama_director dd ON dd.director_id = dr.director_id
JOIN drama d           ON d.drama_id     = dd.drama_id
GROUP BY dr.director_id, dr.name
ORDER BY dramas DESC, avg_rating DESC
LIMIT 15
""",
    "Average rating of each genre": """
SELECT g.name AS genre, COUNT(*) AS dramas,
       ROUND(AVG(d.rating), 2) AS avg_rating
FROM genre g
JOIN drama_genre dg ON dg.genre_id = g.genre_id
JOIN drama d        ON d.drama_id  = dg.drama_id
WHERE d.rating IS NOT NULL
GROUP BY g.genre_id, g.name
ORDER BY avg_rating DESC
""",
}


def ask_page():
    st.header("Ask the data")
    st.caption("Pick a question and fill in the blanks. You get the answer and the SQL behind it.")
    q = st.selectbox("Question", list(ASK_QUESTIONS))
    params = {}

    if q == "Best dramas of a genre":
        genres = run_query("SELECT name FROM genre ORDER BY name")["name"].tolist()
        c1, c2, c3 = st.columns(3)
        params["genre"] = c1.selectbox("Genre", genres)
        params["year"] = c2.slider("Started in or after", 1969, 2025, 2015)
        params["votes"] = c3.select_slider("Minimum votes", [100, 1000, 5000, 20000, 50000], 1000)
    elif q == "Dramas of a writer":
        names = run_query("SELECT DISTINCT w.name FROM writer w JOIN drama_writer dw "
                          "ON dw.writer_id = w.writer_id ORDER BY w.name")["name"].tolist()
        params["writer"] = st.selectbox("Writer (type to search)", names)
    elif q == "Best writers by average rating":
        params["min_dramas"] = st.slider("At least this many rated dramas", 2, 8, 3)
    elif q in ("Dramas of an actor (as a lead)", "Who worked with this actor?"):
        names = run_query("SELECT DISTINCT a.name FROM actor a JOIN drama_lead dl "
                          "ON dl.actor_id = a.actor_id ORDER BY a.name")["name"].tolist()
        params["actor"] = st.selectbox("Actor (type to search)", names)

    sql = ASK_QUESTIONS[q]
    try:
        df = run_query(sql, params)
    except Exception as e:
        st.error(f"Query failed: {e}")
        return
    if df.empty:
        st.info("No rows found.")
    else:
        for c in df.columns:                               # Decimal -> float so numbers show nicely
            if df[c].map(lambda v: isinstance(v, Decimal)).any():
                df[c] = df[c].astype(float)
        st.dataframe(df, hide_index=True)
    with st.expander("SQL used"):
        st.code(sql.strip(), language="sql")


# ---------------------------------------------------------------------------
# Screen: Under the Hood (proof of the database work: Part B schema and Part C cleaning)
# Everything here is read live from PostgreSQL's own catalog, so it always matches the database.
# ---------------------------------------------------------------------------
CORE_TABLES = ["drama", "writer", "director", "actor", "genre",
               "drama_writer", "drama_director", "drama_lead", "drama_genre"]

CONSTRAINTS_SQL = """
SELECT c.conrelid::regclass::text AS table_name,              -- table the rule belongs to
       CASE c.contype WHEN 'p' THEN 'PRIMARY KEY'
                      WHEN 'f' THEN 'FOREIGN KEY'
                      WHEN 'u' THEN 'UNIQUE'
                      WHEN 'c' THEN 'CHECK'
                      ELSE c.contype::text END AS kind,        -- type of rule
       c.conname                 AS rule_name,
       pg_get_constraintdef(c.oid) AS definition               -- the rule itself
FROM pg_constraint c
WHERE c.conrelid::regclass::text = ANY(%s)
ORDER BY table_name, kind, rule_name
"""

INDEXES_SQL = """
SELECT tablename AS table_name, indexname AS index_name, indexdef AS definition
FROM pg_indexes
WHERE schemaname = 'public' AND tablename = ANY(%s)
ORDER BY tablename, indexname
"""

SPEED_TESTS = {
    "Dramas that started in 2019":
        "SELECT title, rating FROM drama WHERE start_year = 2019",
    "Dramas rated 9 or more":
        "SELECT title, rating FROM drama WHERE rating >= 9",
    "Leads of one drama (2 joins)":
        "SELECT d.title, a.name FROM drama d "
        "JOIN drama_lead dl ON dl.drama_id = d.drama_id "
        "JOIN actor a ON a.actor_id = dl.actor_id "
        "WHERE d.title = 'Crash Landing on You'",
}


def explain_plan(sql, indexes_off):
    """Run EXPLAIN ANALYZE on a SELECT, optionally with index scans switched off for this one test."""
    conn = new_connection()
    conn.set_session(readonly=True)                          # this test can only read
    try:
        with conn.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout = 10000")
            if indexes_off:                                  # SET LOCAL lasts only for this test
                cur.execute("SET LOCAL enable_indexscan = off")
                cur.execute("SET LOCAL enable_indexonlyscan = off")
                cur.execute("SET LOCAL enable_bitmapscan = off")
            cur.execute("EXPLAIN (ANALYZE) " + sql)
            lines = [r[0] for r in cur.fetchall()]
        conn.rollback()
    finally:
        conn.close()
    return lines


def plan_summary(lines):
    """(scan type, execution time in ms) taken from the plan text."""
    text = "\n".join(lines)
    scan = re.search(r"(Index Only Scan|Index Scan|Bitmap Heap Scan|Seq Scan)", text)
    ms = re.search(r"Execution Time: ([0-9.]+) ms", text)
    return (scan.group(1) if scan else "?"), (float(ms.group(1)) if ms else None)


def under_hood_page():
    st.header("Database overview")
    st.caption("The database behind the app, read live from PostgreSQL: table sizes, missing values, "
               "rules, indexes and a speed test.")
    tab1, tab2, tab3, tab4 = st.tabs(["Tables and NULLs", "Rules", "Indexes and speed", "Cleaning log"])

    with tab1:
        union = " UNION ALL ".join(
            f"SELECT '{t}' AS table_name, COUNT(*) AS row_count FROM {t}" for t in CORE_TABLES)
        counts = run_query(union + " ORDER BY row_count DESC")
        counts["row_count"] = counts["row_count"].astype(int)
        left, right = st.columns([2, 3])
        left.metric("Total rows in the 9 tables", f"{int(counts['row_count'].sum()):,}")
        left.dataframe(counts, hide_index=True)
        right.bar_chart(counts.set_index("table_name")["row_count"])

        st.subheader("Look inside a table")
        table = st.selectbox("Table", CORE_TABLES)
        cols = run_query("""SELECT column_name, data_type
                            FROM information_schema.columns
                            WHERE table_schema = 'public' AND table_name = %s
                            ORDER BY ordinal_position""", (table,))
        parts = ", ".join(f'COUNT(*) FILTER (WHERE "{c}" IS NULL) AS "n_{i}"'
                          for i, c in enumerate(cols["column_name"]))
        res = run_query(f"SELECT COUNT(*) AS total, {parts} FROM {table}").iloc[0]
        total = int(res["total"])
        cols["null_rows"] = [int(res[f"n_{i}"]) for i in range(len(cols))]
        cols["null_percent"] = [round(100 * n / total, 1) if total else 0.0 for n in cols["null_rows"]]
        st.caption(tf("{t}: {n} rows. NULL means the value is missing.", t=table, n=f"{total:,}"))
        st.dataframe(cols, hide_index=True)

    with tab2:
        rules = run_query(CONSTRAINTS_SQL, (CORE_TABLES,))
        kinds = rules["kind"].value_counts()
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Primary keys", int(kinds.get("PRIMARY KEY", 0)))
        c2.metric("Foreign keys", int(kinds.get("FOREIGN KEY", 0)))
        c3.metric("CHECK rules", int(kinds.get("CHECK", 0)))
        c4.metric("UNIQUE rules", int(kinds.get("UNIQUE", 0)))
        pick = st.selectbox("Show", ["All"] + sorted(rules["kind"].unique().tolist()))
        shown = rules if pick == "All" else rules[rules["kind"] == pick]
        st.dataframe(shown, hide_index=True)
        st.caption("Primary key = every row is unique. Foreign key = a link must point to a row that exists. "
                   "CHECK = a value must pass a test (for example a rating between 0 and 10).")

    with tab3:
        idx = run_query(INDEXES_SQL, (CORE_TABLES,))
        st.metric("Indexes", len(idx))
        st.dataframe(idx, hide_index=True)
        st.caption("Includes the automatic indexes that PostgreSQL makes for every primary key and UNIQUE rule.")

        st.subheader("Speed test (EXPLAIN ANALYZE)")
        name = st.selectbox("Query to test", list(SPEED_TESTS))
        sql = SPEED_TESTS[name]
        st.code(sql, language="sql")
        if st.button("Run speed test"):
            try:
                explain_plan(sql, False)                     # warm-up run so both tests start fair
                normal = explain_plan(sql, False)
                forced = explain_plan(sql, True)
            except Exception as e:
                st.error(f"Speed test failed: {e}")
                return
            (scan_a, ms_a), (scan_b, ms_b) = plan_summary(normal), plan_summary(forced)
            a, b = st.columns(2)
            a.markdown("**Normal (PostgreSQL chooses)**")
            a.metric(scan_a, f"{ms_a} ms")
            a.code("\n".join(normal))
            b.markdown("**Index scans switched off**")
            b.metric(scan_b, f"{ms_b} ms")
            b.code("\n".join(forced))
            st.caption("Our tables are small, so PostgreSQL may choose a Seq Scan even when an index exists. "
                       "That is normal: for a few thousand rows, reading the whole table can be as fast. "
                       "Indexes matter more as the data grows.")

    with tab4:
        st.write("Decisions taken while cleaning the data (queries C1 to C14 in 2_cleaning.sql):")
        st.markdown(
            "- **No duplicate ids** in the 3,550 dramas.\n"
            "- **37 repeated titles kept**: they are different dramas (different ids, years).\n"
            "- **Synopsis placeholder `\\N` turned into real NULLs** (680 rows).\n"
            "- **45 writer and 21 director names were IMDb codes** (nm...), so they were deleted with their links.\n"
            "- **32 groups of similar spellings NOT merged.** Example: Kim Bora and Kim Bo-ra were checked on IMDb "
            "and are two different people.\n"
            "- **Reality and kids shows kept** in the data and noted as a limitation.\n"
            "- The temporary table `kdramas_raw` is kept as evidence of the original data.")


# ---------------------------------------------------------------------------
# Navigation
# ---------------------------------------------------------------------------
def show_wordmark(container, width=None):
    """KFLIX wordmark (light or dark version). width=None fills the container. Returns False if the file is missing."""
    path = logo_file("kflix_logo_dark.png" if is_dark() else "kflix_logo_light.png")
    if not path:
        return False
    try:
        if width:
            container.image(path, width=width)
        else:
            try:
                container.image(path, width="stretch")          # newer Streamlit
            except Exception:
                container.image(path, use_container_width=True)  # older Streamlit
        return True
    except Exception:
        return False


if not show_wordmark(st.sidebar):                        # big wordmark at the top of the sidebar
    try:
        st.logo(APP_ICON)                                # fallback: the drawn icon
    except Exception:
        pass
    st.sidebar.caption("Logo files not found. Put the kflix_logo folder here: " + os.path.dirname(os.path.abspath(__file__)))
if not show_wordmark(st, width=420):                     # wordmark as the page title
    st.title(APP_NAME)
st.caption(APP_TAGLINE)
# ---------------------------------------------------------------------------
# New in KFlix: Top 10 row, "Because you liked", Actors page, Badges, About page
# ---------------------------------------------------------------------------
def because_row():
    """For a signed-in visitor: a row of dramas like their latest favourite (or their best rated drama)."""
    uid = st.session_state.get("user_id")
    if uid is None:
        return
    try:
        base = pd.DataFrame()
        if ensure_favorite_table():
            base = run_query("""SELECT f.drama_id, d.title FROM favorite f JOIN drama d ON d.drama_id = f.drama_id
                                WHERE f.user_id = %s ORDER BY f.added_on DESC, d.title LIMIT 1""", (uid,))
        if base.empty:
            base = run_query("""SELECT ur.drama_id, d.title FROM user_rating ur JOIN drama d ON d.drama_id = ur.drama_id
                                WHERE ur.user_id = %s AND ur.my_rating >= 7
                                ORDER BY ur.my_rating DESC, d.rating DESC NULLS LAST LIMIT 1""", (uid,))
        if base.empty:
            return
        sim = run_query(SIMILAR_SQL, {"given": _py(base["drama_id"][0]), "min_rating": 7.0, "min_votes": 1000}).head(14)
    except Exception:
        return                                           # decoration only: never break the page
    if sim.empty:
        return
    st.subheader(tf("Because you liked {t}", t=base["title"][0]))
    shelf(sim)


ACTOR_DRAMAS_SQL = """
SELECT d.drama_id, d.title, d.start_year, d.rating, d.votes, d.poster_url,
       (SELECT STRING_AGG(a2.name, ', ' ORDER BY dl2.lead_order)
        FROM drama_lead dl2 JOIN actor a2 ON a2.actor_id = dl2.actor_id
        WHERE dl2.drama_id = d.drama_id) AS lead_actors,
       (SELECT STRING_AGG(g2.name, ', ' ORDER BY g2.name)
        FROM drama_genre dg2 JOIN genre g2 ON g2.genre_id = dg2.genre_id
        WHERE dg2.drama_id = d.drama_id) AS genres
FROM drama d
JOIN drama_lead dl ON dl.drama_id = d.drama_id            -- only dramas where this actor is a lead
WHERE dl.actor_id = %s
ORDER BY d.rating DESC NULLS LAST, d.votes DESC NULLS LAST
"""

ACTOR_COSTARS_SQL = """
SELECT a.actor_id, a.name, COUNT(*) AS together           -- how many dramas the two actors led together
FROM drama_lead x
JOIN drama_lead y ON y.drama_id = x.drama_id AND y.actor_id <> x.actor_id
JOIN actor a      ON a.actor_id = y.actor_id
WHERE x.actor_id = %s
GROUP BY a.actor_id, a.name
ORDER BY together DESC, a.name
LIMIT 8
"""

ACTOR_GENRES_SQL = """
SELECT g.name, COUNT(*) AS n
FROM drama_lead dl
JOIN drama_genre dg ON dg.drama_id = dl.drama_id
JOIN genre g        ON g.genre_id  = dg.genre_id
WHERE dl.actor_id = %s
GROUP BY g.name
ORDER BY n DESC, g.name
LIMIT 3
"""


@st.cache_data(ttl=3600, show_spinner=False)
def actor_labels():
    """({label: actor_id}, {actor_id: label}) for every actor; same names get the id added so labels stay unique."""
    df = run_query("SELECT actor_id, name FROM actor ORDER BY name")
    seen, to_id, to_label = {}, {}, {}
    for _, r in df.iterrows():
        seen[r["name"]] = seen.get(r["name"], 0) + 1
        label = r["name"] if seen[r["name"]] == 1 else f"{r['name']} [{r['actor_id']}]"
        to_id[label] = _py(r["actor_id"])
        to_label[_py(r["actor_id"])] = label
    return to_id, to_label


@st.cache_data(ttl=3600, show_spinner=False)
def busiest_actor_id():
    df = run_query("SELECT actor_id FROM drama_lead GROUP BY actor_id ORDER BY COUNT(*) DESC, actor_id LIMIT 1")
    return None if df.empty else _py(df["actor_id"][0])


def set_actor(label):
    st.session_state["actor_pick"] = label


def actors_page():
    st.header("Actors")
    st.caption("Pick an actor to see their dramas, favourite genres and most frequent co-stars.")
    to_id, to_label = actor_labels()
    if not to_id:
        empty_state("No actors found", "The actor table is empty.")
        return
    if st.session_state.get("actor_pick") not in to_id:
        st.session_state["actor_pick"] = to_label.get(busiest_actor_id(), next(iter(to_id)))
    pick = st.selectbox("Choose an actor (type to search)", list(to_id), key="actor_pick")
    aid = to_id[pick]
    dramas = run_query(ACTOR_DRAMAS_SQL, (aid,))
    if dramas.empty:
        empty_state(tf("No dramas found for {name}", name=pick), "This actor has no lead role in the database yet.")
        return
    genres = run_query(ACTOR_GENRES_SQL, (aid,))
    rated = dramas.dropna(subset=["rating"])
    years = dramas["start_year"].dropna()
    initials = "".join(w[0] for w in re.split(r"[\s\[]+", pick.split(" [")[0]) if w)[:2].upper() or "?"
    stats = [f'<div class="kd-stat"><b>{len(dramas)}</b> {html.escape(t("lead dramas"))}</div>']
    if not rated.empty:
        best = rated.iloc[0]
        stats.append(f'<div class="kd-stat"><b>{rated["rating"].mean():.2f}</b> {html.escape(t("average rating"))}</div>')
        stats.append(f'<div class="kd-stat">{html.escape(t("Best"))}: <b>{html.escape(str(best["title"]))}</b> ★ {float(best["rating"]):.1f}</div>')
    if not years.empty:
        stats.append(f'<div class="kd-stat"><b>{int(years.min())}</b> to <b>{int(years.max())}</b></div>')
    chips = genre_chips(", ".join(genres["name"]), 3) if not genres.empty else ""
    st.markdown(f'<div class="kd-actor"><div class="kd-ava">{html.escape(initials)}</div><div>'
                f'<div class="kd-an">{html.escape(pick.split(" [")[0])}</div>{chips}'
                f'<div class="kd-stats">{"".join(stats)}</div></div></div>', unsafe_allow_html=True)
    st.caption("The database has no actor photos, so the circle shows initials.")

    costars = run_query(ACTOR_COSTARS_SQL, (aid,))
    if not costars.empty:
        st.subheader("Most frequent co-stars")
        cols = st.columns(4)
        for i, (_, r) in enumerate(costars.iterrows()):
            label = to_label.get(_py(r["actor_id"]))
            if label:
                cols[i % 4].button(f"{r['name']} · {int(r['together'])}", key=f"co_{_py(r['actor_id'])}",
                                   on_click=set_actor, args=(label,))
    st.subheader("Dramas")
    trailer_player("disc")
    show_posters(dramas)
    st.caption("Behind this screen: three queries on drama_lead (dramas, co-stars via a self-join, favourite genres).")


def badges_tab(uid):
    """Achievements that unlock from what the visitor watched, rated, saved and planned."""
    ensure_favorite_table()
    try:
        watched = int(run_query("SELECT COUNT(*) AS n FROM user_rating WHERE user_id = %s", (uid,))["n"][0])
        harsh = int(run_query("SELECT COUNT(*) AS n FROM user_rating WHERE user_id = %s AND my_rating <= 5", (uid,))["n"][0])
        planned = int(run_query("SELECT COUNT(*) AS n FROM watchlist WHERE user_id = %s", (uid,))["n"][0])
        saved = int(run_query("SELECT COUNT(*) AS n FROM favorite WHERE user_id = %s", (uid,))["n"][0])
        gems = int(run_query("""SELECT COUNT(*) AS n FROM user_rating ur JOIN drama d ON d.drama_id = ur.drama_id
                                WHERE ur.user_id = %s AND d.rating >= 8.5 AND d.votes BETWEEN 100 AND 1999""", (uid,))["n"][0])
        top = run_query("""SELECT g.name, COUNT(*) AS n
                           FROM (SELECT drama_id FROM user_rating WHERE user_id = %s
                                 UNION SELECT drama_id FROM favorite WHERE user_id = %s) u
                           JOIN drama_genre dg ON dg.drama_id = u.drama_id
                           JOIN genre g ON g.genre_id = dg.genre_id
                           GROUP BY g.name ORDER BY n DESC, g.name LIMIT 1""", (uid, uid))
    except Exception:
        st.info("Badges could not be loaded right now.")
        return
    fav_genre, fav_n = (top["name"][0], int(top["n"][0])) if not top.empty else (None, 0)
    badges = [
        ("🎬", "First Episode", "Mark your first drama as watched", watched, 1),
        ("🍿", "Binge Starter", "Watch 5 dramas", watched, 5),
        ("📺", "Drama Addict", "Watch 15 dramas", watched, 15),
        ("💖", "Collector", "Save 5 favourites", saved, 5),
        ("📝", "Planner", "Put 10 dramas on your watchlist", planned, 10),
        ("💎", "Hidden Gem Hunter", "Watch 3 hidden gems", gems, 3),
        ("🎭", tf("{g} Lover", g=t(fav_genre)) if fav_genre else t("Genre Lover"),
         "Watch or save 3 dramas of one genre", fav_n, 3),
        ("🧐", "Honest Critic", "Give a drama 5 or less", harsh, 1),
    ]
    earned = sum(1 for b in badges if b[3] >= b[4])
    st.subheader(tf("You earned {n} of {m} badges", n=earned, m=len(badges)))
    cards = []
    for icon, name, desc, have, goal in sorted(badges, key=lambda b: b[3] < b[4]):
        done = have >= goal
        pct = int(min(have / goal, 1) * 100)
        cards.append(f'<div class="kd-bdg{"" if done else " off"}"><div class="ic">{icon}</div>'
                     f'<div class="nm">{html.escape(t(name))}</div><div class="ds">{html.escape(t(desc))}</div>'
                     f'<div class="kd-bar"><i style="width:{pct}%"></i></div>'
                     f'<div class="ds">{min(have, goal)} / {goal}</div></div>')
    st.markdown('<div class="kd-bdgs">' + "".join(cards) + '</div>', unsafe_allow_html=True)


@st.cache_data(ttl=3600, show_spinner=False)
def about_posters():
    return run_query("""SELECT title, poster_url FROM drama
                        WHERE poster_url IS NOT NULL AND rating >= 8 AND votes >= 20000
                        ORDER BY rating DESC, votes DESC LIMIT 18""")


def go_discover():
    st.session_state["kd_page"] = "Discover"
    st.session_state["kd_main"] = "Discover"
    st.session_state["kd_tech"] = None


def about_page():
    kicker = html.escape(t("KOREAN DRAMA UNIVERSE"))
    headline = html.escape(t(APP_TAGLINE))
    intro = html.escape(t("Pick a mood, take a quiz, explore actors and keep your own list. Every answer comes straight from a PostgreSQL database."))
    st.markdown(f'<div class="kd-ab-hero"><div class="kd-ab-k">{kicker}</div><div class="kd-ab-t">{headline}</div>'
                f'<div class="kd-ab-s">{intro}</div></div>', unsafe_allow_html=True)
    st.button(t("Start exploring"), type="primary", on_click=go_discover, key="kd_cta")
    try:
        pics = about_posters()
        if not pics.empty:
            imgs = "".join(f'<img src="{html.escape(str(r["poster_url"]), quote=True)}" alt="{html.escape(str(r["title"]), quote=True)}" loading="lazy">'
                           for _, r in pics.iterrows())
            st.markdown(f'<div class="kd-marq"><div class="kd-marq-in">{imgs}{imgs}</div></div>', unsafe_allow_html=True)
    except Exception:
        pass                                             # decoration only: never break the page
    try:
        r = stats_row().iloc[0]
        tiles = [(f"{int(r['dramas']):,}", "Dramas"), (f"{int(r['actors']):,}", "Actors"),
                 (f"{float(r['avg_rating']):.2f}", "Average rating"), (f"{int(r['first_year'])} to {int(r['last_year'])}", "Years covered")]
        st.markdown('<div class="kd-tiles">' + "".join(
            f'<div class="kd-tile"><div class="n">{html.escape(n)}</div><div class="l">{html.escape(t(l))}</div></div>'
            for n, l in tiles) + '</div>', unsafe_allow_html=True)
    except Exception:
        pass
    st.subheader("What you can do")
    screens = [
        ("Discover", "Pick a mood and get top picks, a Top 10 row and shelves of hidden gems."),
        ("Mood quiz", "Three quick questions and one perfect drama for tonight."),
        ("Find similar", "Choose a drama you liked and see why we suggest others."),
        ("Actors", "An actor's dramas, favourite genres and most frequent co-stars."),
        ("Taste Card", "Turn three favourite dramas into a shareable picture."),
        ("My list", "Watchlist, your own ratings, favourites, recommendations and badges."),
        ("Trends", "Rating trends and a year x genre heatmap."),
        ("Data stories", "Four questions answered with SQL."),
        ("Connections", "Six degrees between actors and a writer-actor network."),
        ("Ask the data", "Pick a question and see the answer with its SQL."),
        ("Database overview", "Tables, rules, indexes and a live speed test."),
    ]
    st.markdown('<div class="kd-grid">' + "".join(
        f'<div class="kd-card2"><div class="h">{html.escape(t(n))}</div><div class="d">{html.escape(t(d))}</div></div>'
        for n, d in screens) + '</div>', unsafe_allow_html=True)
    st.subheader("How it works")
    a, b, c = st.columns(3)
    a.markdown("**1. Data**  \nDramas, writers, directors, actors and genres, cleaned and loaded into PostgreSQL.")
    b.markdown("**2. Database**  \nNine linked tables with primary keys, foreign keys, CHECK rules and indexes.")
    c.markdown("**3. App**  \nEvery screen runs SQL queries (joins, EXISTS, recursive WITH) and shows the result with Streamlit.")
    st.subheader("Built with")
    st.markdown("PostgreSQL · DBeaver · Python · Streamlit · Altair · Pillow")


PAGES = {"About": "About", "Discover": "Discover", "Mood quiz": "Mood quiz", "Find similar": "Find similar",
         "Actors": "Actors", "Taste Card": "Taste Card", "My list": "My list", "Trends": "Trends",
         "Data stories": "Data stories", "Connections": "Connections", "Ask the data": "Ask the data",
         "Database overview": "Database overview"}      # the first one is the screen the app opens on
st.sidebar.radio("Language", ["English", "한국어"], horizontal=True, key="kd_lang", label_visibility="collapsed")   # English or Korean
st.sidebar.toggle("🌙 Dark mode", value=False, key="kd_dark")                                   # own Light / Dark switch
st.sidebar.toggle("🎨 Mood colours", value=True, key="kd_mood_colours")                          # off = always pink KFlix colours
NAV_ICONS = {"About": "✿", "Discover": "✧", "Mood quiz": "☆", "Find similar": "ෆ", "Actors": "♡", "Connections": "❀",
             "Taste Card": "౨ৎ", "My list": "ッ", "Trends": "❖", "Data stories": "⋆", "Ask the data": "☾",
             "Database overview": "✦"}              # symbol in front of each screen name: change them here
MAIN_PAGES = ["About", "Discover", "Mood quiz", "Find similar", "Actors", "Connections", "Taste Card", "My list"]
TECH_PAGES = ["Trends", "Data stories", "Ask the data", "Database overview"]       # the "Behind the scenes" group


def nav_label(name):
    return f"{NAV_ICONS.get(name, '')}  {t(name)}"


def nav_go(group):
    """A screen was picked in one of the two menus: remember it and clear the other menu."""
    other = "kd_tech" if group == "kd_main" else "kd_main"
    st.session_state["kd_page"] = st.session_state[group]
    st.session_state[other] = None


st.session_state.setdefault("kd_page", "About")
st.session_state.setdefault("kd_main", "About")
st.session_state.setdefault("kd_tech", None)
st.sidebar.radio("Screens", MAIN_PAGES, index=None, key="kd_main", format_func=nav_label,
                 on_change=nav_go, args=("kd_main",))
with st.sidebar.expander(t("Behind the scenes"), expanded=st.session_state["kd_page"] in TECH_PAGES):
    st.radio("Behind the scenes", TECH_PAGES, index=None, key="kd_tech", format_func=nav_label,
             on_change=nav_go, args=("kd_tech",), label_visibility="collapsed")
page = PAGES[st.session_state["kd_page"]]
st.sidebar.toggle("Cursor ripple effect", value=False, key="fx_on")      # ripple on/off
if page == "Discover":
    discover_page()
elif page == "Mood quiz":
    mood_quiz_page()
elif page == "Find similar":
    find_similar_page()
elif page == "Actors":
    actors_page()
elif page == "About":
    about_page()
elif page == "Taste Card":
    taste_card_page()
elif page == "My list":
    my_list_page()
elif page == "Trends":
    trends_page()
elif page == "Data stories":
    stories_page()
elif page == "Connections":
    connections_page()
elif page == "Ask the data":
    ask_page()
else:
    under_hood_page()

st.markdown(f'<div class="kd-footer"><b>KFlix</b> · {html.escape(t("Korean Drama Universe"))}</div>', unsafe_allow_html=True)
