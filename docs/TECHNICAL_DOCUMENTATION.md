# Signal Stack - Technical Architecture

## 1. System Architecture
- Frontend: Streamlit Executive Light Workspace (5 horizontal workspaces covering all 8 required dashboard capabilities).
- Database: SQLite (signal_stack.db) via SQLAlchemy ORM (Company, Source, SignalRecord, BriefReport, AuditLog).
- Crawler: Ethical requests + BeautifulSoup4 + trafilatura pipeline enforcing robots.txt, domain rate limits, and SHA-256 deduplication.
- AI Engine: Google Gemini Free Tier structured JSON reasoning for company research, 10-question adaptive interviews, context-change source reassessment, multi-factor signal scoring (separating Source Reliability, Evidence Strength, and Strategic Relevance), and 10-section Monday Morning Brief synthesis.
- Automation: APScheduler background jobs for weekly Monday 08:00 brief generation and monthly 1st-of-month source-health audits with UI logging.
