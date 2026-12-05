# Signal Stack — Executive Intelligence Engine

AI-powered strategic intelligence suite built with Streamlit, Google Gemini, SQLite, and APScheduler.

## Architecture
- `app.py`: 8-tab Streamlit Executive Intelligence dashboard and background scheduler.
- `engine.py`: Gemini API intelligence workflows, adaptive interview, and 6-factor signal ranking.
- `crawler.py`: Polite web scraper (`robots.txt` aware), file parser (CSV/XLSX/PDF/TXT), and SHA-256 deduplication.
- `database.py`: SQLAlchemy 2.0 ORM models and local SQLite persistence (`signal_stack.db`).

## Quick Start
1. Activate venv: `.\venv\Scripts\Activate.ps1`
2. Install dependencies: `pip install -r requirements.txt`
3. Add `GEMINI_API_KEY=your_key` inside `.env`
4. Run app: `streamlit run app.py`
