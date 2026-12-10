# KFlix: Korean Drama Universe

KFlix is a K-drama discovery app built on a PostgreSQL database of over 3,500 dramas.
Pick a mood or take a quick quiz and it tells you what to watch tonight, with a short story,
a rating and a trailer for every drama.

**Live app:** https://kdrama-universe-bmur5r9cpen9ubenrtlhaw.streamlit.app/
<!-- Add 2 or 3 screenshots here, for example:
![Discover](screenshots/discover.png)
-->

## Features

- **Trailers:** watch the trailer inside the app (with a YouTube key) or open it on YouTube with one click.
- **Discover:** choose a mood and get top-rated dramas. Hover over a poster to read the story, rating and genres. A "Tonight's top pick" banner suggests one drama with a trailer and a save button.
- **Mood quiz:** three quick questions and the app picks one drama for tonight.
- **Find similar:** pick a drama you loved and get suggestions with the same writer, lead actor or genres, with the reason.
- **Actors:** an actor's dramas, favourite genres and most frequent co-stars.
- **Connections:** "Six Degrees of K-Drama" between two actors, and a writer-actor network.
- **Taste Card:** turn three favourite dramas into a shareable picture.
- **My list:** watchlist, favourites, your own ratings, personal recommendations and badges.
- **Behind the scenes:** Trends (rating by year and a year x genre heatmap), Data stories (four questions answered with SQL), Ask the data (pick a question, see the answer and its SQL) and Database overview (tables, rules, indexes and a live speed test).
- **Design:** light and dark mode, English and Korean language switch, mood-based colours and an optional cursor ripple effect.

## Built with

PostgreSQL, Python, Streamlit, Altair, pandas and Pillow.

## Project files

| File | What it is |
|---|---|
| `kkdrama_app.py` | the Streamlit app (rename it if your main file has another name) |
| `kflix_logo/` | the three logo images used by the app |
| `1_schema.sql` | creates the tables, keys and rules |
| `2_cleaning.sql` | cleans and loads the data |
| `3_questions.sql` | the SQL questions the app screens are based on |
| `requirements.txt` | Python packages |
| `.streamlit/config.toml` | theme colour and toolbar setting |

## Run it on your computer

1. Create the database in PostgreSQL, then run `1_schema.sql` and `2_cleaning.sql` on it.
2. Install the packages:
   ```
   pip install -r requirements.txt
   ```
3. Create the file `.streamlit/secrets.toml` (never upload this file to GitHub):
   ```
   DB_PASSWORD = "your database password"
   # optional: lets trailers play inside the app
   YOUTUBE_API_KEY = "your YouTube Data API key"
   ```
   Other settings (`DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_SSLMODE`) default to a local database named `kdrama`.
4. Start the app:
   ```
   python -m streamlit run kkdrama_app.py
   ```

## Deploy on Streamlit Community Cloud

1. Put the app, the `kflix_logo` folder and `requirements.txt` in a GitHub repository.
2. Create the app on Streamlit Community Cloud and choose the main file.
3. In the app's **Settings > Secrets**, add the details of an online PostgreSQL database
   (`DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_SSLMODE = "require"`) and, optionally, `YOUTUBE_API_KEY`.

`requirements.txt`:

```
streamlit>=1.42
pandas
altair
psycopg2-binary
Pillow
```
