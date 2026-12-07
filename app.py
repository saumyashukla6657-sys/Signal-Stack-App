from datetime import datetime, timezone
import streamlit as st
from apscheduler.schedulers.background import BackgroundScheduler
import database as db
import crawler
import engine

st.set_page_config(page_title="Signal Stack | Intelligence Engine", page_icon="📡", layout="wide")

st.markdown("""
<style>
[data-testid="stAppDeployButton"], .stDeployButton, #MainMenu, footer { display: none !important; }
.block-container { padding-top: 1.3rem; padding-bottom: 2.5rem; max-width: 1400px; }
section[data-testid="stSidebar"] { background-color: #FFFFFF; border-right: 1px solid #E2E8F0; }
.hero-banner {
    background: #FFFFFF; border: 1px solid #E2E8F0; border-left: 4px solid #2563EB;
    padding: 1.25rem 1.6rem; border-radius: 12px; color: #0F172A; margin-bottom: 1.1rem;
    box-shadow: 0 1px 3px rgba(15, 23, 42, 0.05);
}
.hero-banner h1 { margin: 0; font-size: 1.55rem; color: #0F172A; font-weight: 800; }
.hero-banner p { margin: 0.35rem 0 0 0; color: #475569; font-size: 0.9rem; }
.kpi-card {
    background: #FFFFFF; border: 1px solid #E2E8F0; border-top: 3px solid #2563EB;
    border-radius: 10px; padding: 1rem; text-align: center;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}
.kpi-val { font-size: 1.65rem; font-weight: 800; color: #0F172A; }
.kpi-lbl { font-size: 0.74rem; font-weight: 700; color: #64748B; text-transform: uppercase; letter-spacing: 0.05em; }
.signal-card {
    background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px;
    padding: 1rem 1.2rem; margin-bottom: 0.8rem; color: #0F172A;
}
.badge {
    display: inline-block; padding: 0.18rem 0.6rem; border-radius: 999px;
    font-size: 0.72rem; font-weight: 700; background: #EFF6FF; color: #1D4ED8; margin-right: 0.4rem;
}
.badge-opp { background: #DCFCE7; color: #15803D; }
.badge-threat { background: #FEE2E2; color: #B91C1C; }
div[role="radiogroup"] {
    flex-direction: row !important; flex-wrap: wrap !important; gap: 6px !important;
    background: #FFFFFF; padding: 8px; border-radius: 10px; border: 1px solid #E2E8F0;
}
</style>
""", unsafe_allow_html=True)

db.init_db()

# --- Original Clean Dark UI ---
st.markdown("""
<style>
    .block-container { padding-top: 1.5rem; padding-bottom: 3rem; }
    [data-testid='stAppDeployButton'], .stDeployButton { display: none !important; }
    .hero-banner {
        background: linear-gradient(125deg, #0f172a 0%, #1e293b 60%, #0f766e 100%);
        padding: 1.5rem 2rem; border-radius: 12px; color: white; margin-bottom: 1.2rem;
    }
    .hero-banner h1 { margin: 0; font-size: 1.7rem; }
    .hero-banner p { margin: 0.35rem 0 0 0; color: #cbd5e1; font-size: 0.92rem; }
    .kpi-card {
        background: #0f172a; border: 1px solid #1e293b; border-radius: 10px;
        padding: 1rem; text-align: center;
    }
    .kpi-val { font-size: 1.6rem; font-weight: 700; color: #38bdf8; }
    .kpi-lbl { font-size: 0.78rem; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.05em; }
    .signal-card {
        background: #0f172a; border: 1px solid #1e293b; border-radius: 10px;
        padding: 1rem 1.2rem; margin-bottom: 0.8rem;
    }
    .badge {
        display: inline-block; padding: 0.15rem 0.55rem; border-radius: 999px;
        font-size: 0.72rem; font-weight: 600; background: #1e293b; color: #38bdf8; margin-right: 0.4rem;
    }
    .badge-opp { background: #064e3b; color: #6ee7b7; }
    .badge-threat { background: #7f1d1d; color: #fca5a5; }
</style>
""", unsafe_allow_html=True)

# --- Background Automation (Weekly Brief + Monthly Health Audit) ---
def run_monthly_health_audit(company_id: int):
    session = db.SessionLocal()
    try:
        sources = session.query(db.Source).filter_by(company_id=company_id).all()
        dead_count = 0
        for s in sources:
            res = crawler.fetch_clean_content(s.url)
            s.last_checked = datetime.now(timezone.utc)
            if res["status"].startswith(("http_4", "http_5", "error")):
                s.health_status = "dead"
                dead_count += 1
            else:
                s.health_status = "healthy"
        session.add(db.AuditLog(
            company_id=company_id,
            job_type="monthly_audit",
            status="success",
            details=f"Audited {len(sources)} sources. Dead/unreachable: {dead_count}."
        ))
        session.commit()
    except Exception as e:
        session.add(db.AuditLog(company_id=company_id, job_type="monthly_audit", status="failed", details=str(e)))
        session.commit()
    finally:
        session.close()

def run_weekly_brief_job(company_id: int):
    session = db.SessionLocal()
    try:
        company = session.get(db.Company, company_id)
        if not company:
            return
        sources = session.query(db.Source).filter_by(company_id=company_id, is_approved=True).all()
        context = {
            "summary": company.summary,
            "verified_facts": company.verified_facts,
            "interview": company.interview_history,
            "notes": company.profile_notes
        }
        new_count = 0
        for s in sources:
            if s.category == "Internal":
                continue
            crawled = crawler.fetch_clean_content(s.url)
            if crawled["status"] != "ok":
                continue
            if session.query(db.SignalRecord).filter_by(company_id=company_id, content_hash=crawled["hash"]).first():
                continue
            analysis = engine.analyze_signal(company.name, context, {"name": s.name, "category": s.category, "url": s.url}, crawled["text"])
            if analysis.get("is_relevant", True):
                session.add(db.SignalRecord(
                    company_id=company_id,
                    source_id=s.id,
                    category=s.category,
                    title=analysis.get("title", s.name),
                    url=s.url,
                    evidence_snippet=analysis.get("evidence_snippet", ""),
                    interpretation=analysis.get("interpretation", ""),
                    signal_type=analysis.get("signal_type", "Neutral"),
                    business_area=analysis.get("business_area", "General"),
                    relevance_score=analysis.get("relevance_score", 0),
                    impact_score=analysis.get("impact_score", 0),
                    urgency_score=analysis.get("urgency_score", 0),
                    credibility_score=analysis.get("credibility_score", 0),
                    recency_score=analysis.get("recency_score", 0),
                    novelty_score=analysis.get("novelty_score", 0),
                    total_rank_score=analysis.get("total_rank_score", 0),
                    content_hash=crawled["hash"]
                ))
                new_count += 1
        session.commit()

        signals = session.query(db.SignalRecord).filter_by(company_id=company_id).order_by(db.SignalRecord.total_rank_score.desc()).limit(25).all()
        sig_dicts = [{
            "category": x.category, "title": x.title, "url": x.url, "evidence": x.evidence_snippet,
            "interpretation": x.interpretation, "type": x.signal_type, "rank_score": x.total_rank_score,
            "verification": x.verification_status, "discovered_at": str(x.discovered_at)
        } for x in signals]
        brief_md = engine.generate_monday_brief(company.name, context, sig_dicts)
        session.add(db.BriefReport(company_id=company_id, markdown_content=brief_md))
        session.add(db.AuditLog(
            company_id=company_id,
            job_type="weekly_brief",
            status="success",
            details=f"Crawled {len(sources)} sources, added {new_count} new signals, generated brief."
        ))
        session.commit()
    except Exception as e:
        session.add(db.AuditLog(company_id=company_id, job_type="weekly_brief", status="failed", details=str(e)))
        session.commit()
    finally:
        session.close()

@st.cache_resource
def start_scheduler():
    sched = BackgroundScheduler()
    sched.start()
    return sched

scheduler = start_scheduler()

# --- Sidebar Navigation ---
session = db.SessionLocal()
companies = session.query(db.Company).all()

st.sidebar.title("📡 Signal Stack")
company_names = {f"{c.name} (#{c.id})": c.id for c in companies}
selected_label = st.sidebar.selectbox("Active Company", ["+ New Company"] + list(company_names.keys()))
active_company = session.get(db.Company, company_names[selected_label]) if selected_label != "+ New Company" else None

page = st.sidebar.radio("Navigation", [
    "1. Company Setup",
    "2. Company Intelligence Profile",
    "3. AI Interview (10 Questions)",
    "4. Signal Stack",
    "5. Source Manager",
    "6. Intelligence Feed",
    "7. Monday Brief",
    "8. Settings & Automation"
])

# --- Hero Header & Live KPI Row ---
st.markdown(f"""
<div class="hero-banner">
    <h1>📡 Signal Stack — Executive Intelligence Engine</h1>
    <p>Active Entity: <b>{active_company.name if active_company else "No Company Selected"}</b> | Automated Customer, Competitor, Market & Internal Signal Monitoring</p>
</div>
""", unsafe_allow_html=True)

if active_company:
    src_cnt = session.query(db.Source).filter_by(company_id=active_company.id).count()
    sig_cnt = session.query(db.SignalRecord).filter_by(company_id=active_company.id).count()
    q_cnt = len(active_company.interview_history or [])
    brf_cnt = session.query(db.BriefReport).filter_by(company_id=active_company.id).count()
    k1, k2, k3, k4 = st.columns(4)
    k1.markdown(f'<div class="kpi-card"><div class="kpi-val">{q_cnt}/10</div><div class="kpi-lbl">Interview Progress</div></div>', unsafe_allow_html=True)
    k2.markdown(f'<div class="kpi-card"><div class="kpi-val">{src_cnt}</div><div class="kpi-lbl">Monitored Sources</div></div>', unsafe_allow_html=True)
    k3.markdown(f'<div class="kpi-card"><div class="kpi-val">{sig_cnt}</div><div class="kpi-lbl">Ranked Signals</div></div>', unsafe_allow_html=True)
    k4.markdown(f'<div class="kpi-card"><div class="kpi-val">{brf_cnt}</div><div class="kpi-lbl">Executive Briefs</div></div>', unsafe_allow_html=True)
    st.write("")

# --- TAB 1: COMPANY SETUP ---
if page == "1. Company Setup":
    st.subheader("1. Company Setup & Initial Research")
    with st.form("setup_form"):
        name = st.text_input("Company Name", placeholder="e.g., MeetUniversity")
        website = st.text_input("Website URL", placeholder="e.g., https://www.meetuniversity.com")
        submitted = st.form_submit_button("Run Initial Research")
        if submitted and name and website:
            with st.spinner("Crawling website and analyzing public context..."):
                scraped = crawler.fetch_clean_content(website)
                research = engine.research_company(name, website, scraped["text"])
                comp = db.Company(
                    name=name,
                    website=website,
                    summary=research.get("summary", ""),
                    industry=research.get("industry", ""),
                    verified_facts=research.get("verified_facts", []),
                    assumptions=research.get("assumptions", [])
                )
                session.add(comp)
                session.commit()
                st.success(f"Created profile for {name}! Select it in the sidebar to continue.")
                st.rerun()

# --- TAB 2: COMPANY INTELLIGENCE PROFILE ---
elif page == "2. Company Intelligence Profile":
    st.subheader("2. Company Intelligence Profile")
    if not active_company:
        st.info("Create or select a company first.")
    else:
        st.markdown(f"**Industry:** `{active_company.industry}`")
        st.write(active_company.summary)

        col1, col2 = st.columns(2)
        with col1:
            st.markdown("### ✅ Verified Facts")
            for f in active_company.verified_facts:
                st.markdown(f"- {f}")
        with col2:
            st.markdown("### 🤔 Initial Assumptions")
            for a in active_company.assumptions:
                st.markdown(f"- {a}")

        st.divider()
        st.subheader("🧭 Founder Context & Strategic Priorities")
        new_notes = st.text_area(
            "Edit business focus, target segments, or strategic priorities (triggers Signal Stack reassessment):",
            value=active_company.profile_notes or "",
            height=140
        )
        if st.button("Save & Reassess Signal Stack"):
            active_company.profile_notes = new_notes
            session.commit()
            sources = session.query(db.Source).filter_by(company_id=active_company.id).all()
            if sources:
                with st.spinner("Reassessing source relevance against updated business context..."):
                    src_list = [{"id": s.id, "category": s.category, "name": s.name, "justification": s.justification} for s in sources]
                    reassess = engine.reassess_sources_on_context_change(
                        active_company.name,
                        {"summary": active_company.summary, "notes": new_notes, "interview": active_company.interview_history},
                        src_list
                    )
                    for s in sources:
                        if s.id in reassess.get("low_relevance_ids", []):
                            s.health_status = "low_relevance"
                    for rec in reassess.get("recommended_new_sources", []):
                        session.add(db.Source(
                            company_id=active_company.id,
                            category=rec.get("category", "Market"),
                            name=rec.get("name", "New Source"),
                            url=rec.get("url", ""),
                            justification=rec.get("justification", ""),
                            is_approved=False
                        ))
                    session.add(db.AuditLog(
                        company_id=active_company.id,
                        job_type="context_reassessment",
                        status="success",
                        details=reassess.get("explanation", "Updated source relevance.")
                    ))
                    session.commit()
                    st.warning(f"Context Updated! {reassess.get('explanation')}")
            else:
                st.success("Profile notes saved.")

# --- TAB 3: ADAPTIVE AI INTERVIEW ---
elif page == "3. AI Interview (10 Questions)":
    st.subheader("3. Adaptive 10-Question Founder Interview")
    if not active_company:
        st.info("Create or select a company first.")
    else:
        history = list(active_company.interview_history or [])
        st.progress(min(len(history) / 10.0, 1.0), text=f"Completed {len(history)} of 10 questions")

        if len(history) < 10:
            q_key = f"current_q_{active_company.id}_{len(history)}"
            if q_key not in st.session_state:
                with st.spinner("Generating tailored question..."):
                    st.session_state[q_key] = engine.generate_interview_question(
                        {"name": active_company.name, "summary": active_company.summary, "facts": active_company.verified_facts},
                        history
                    )
            q_obj = st.session_state[q_key]
            st.markdown(f"#### Question {len(history) + 1}: {q_obj.get('focus_area', '')}")
            st.info(q_obj.get("question", ""))
            st.caption(f"Why this matters: {q_obj.get('rationale', '')}")

            ans = st.text_area("Your Answer:", key=f"ans_{len(history)}")
            c1, c2 = st.columns([1, 1])
            if c1.button("Submit Answer"):
                history.append({"q": q_obj["question"], "a": ans, "skipped": False})
                active_company.interview_history = history
                session.commit()
                st.rerun()
            if c2.button("Skip (Confidential)"):
                history.append({"q": q_obj["question"], "a": "[Skipped - Confidential]", "skipped": True})
                active_company.interview_history = history
                session.commit()
                st.rerun()
        else:
            st.success("All 10 interview questions completed!")

        if history:
            st.divider()
            st.subheader("Recorded Interview Answers")
            for idx, item in enumerate(history, 1):
                st.markdown(f"**Q{idx}:** {item['q']}  \n*Answer:* {item['a']}")

# --- TAB 4: SIGNAL STACK ---
elif page == "4. Signal Stack":
    st.subheader("4. Signal Stack (4 Intelligence Pillars)")
    if not active_company:
        st.info("Create or select a company first.")
    else:
        colA, colB = st.columns([2, 1])
        with colA:
            if st.button("🔍 Auto-Discover & Justify Sources (Customers, Competitors, Market)"):
                with st.spinner("Discovering competitors, customer threads, and market feeds..."):
                    sources = engine.discover_sources(
                        active_company.name,
                        active_company.website,
                        {"summary": active_company.summary, "facts": active_company.verified_facts, "interview": active_company.interview_history, "notes": active_company.profile_notes}
                    )
                    for s in sources:
                        session.add(db.Source(
                            company_id=active_company.id,
                            category=s.get("category", "Market"),
                            name=s.get("name", "Source"),
                            url=s.get("url", ""),
                            justification=s.get("justification", ""),
                            is_approved=True
                        ))
                    session.commit()
                    st.success(f"Added {len(sources)} justified sources!")
                    st.rerun()

        with colB:
            uploaded = st.file_uploader("Upload Internal Data (CSV, XLSX, PDF, TXT)", type=["csv", "xlsx", "pdf", "txt"])
            if uploaded and st.button("Ingest Internal File"):
                raw_txt = crawler.parse_uploaded_file(uploaded.name, uploaded.read())
                src = db.Source(
                    company_id=active_company.id,
                    category="Internal",
                    name=f"Internal Upload: {uploaded.name}",
                    url=f"internal://{uploaded.name}",
                    justification="Founder-uploaded internal customer/sales data for objection and pattern analysis.",
                    is_approved=True
                )
                session.add(src)
                session.commit()
                analysis = engine.analyze_signal(active_company.name, {"summary": active_company.summary}, {"name": src.name, "category": "Internal"}, raw_txt)
                session.add(db.SignalRecord(
                    company_id=active_company.id,
                    source_id=src.id,
                    category="Internal",
                    title=analysis.get("title", uploaded.name),
                    url=src.url,
                    evidence_snippet=analysis.get("evidence_snippet", raw_txt[:400]),
                    interpretation=analysis.get("interpretation", ""),
                    signal_type=analysis.get("signal_type", "Neutral"),
                    relevance_score=analysis.get("relevance_score", 8),
                    impact_score=analysis.get("impact_score", 8),
                    urgency_score=analysis.get("urgency_score", 7),
                    credibility_score=10.0,
                    recency_score=9.0,
                    novelty_score=8.0,
                    total_rank_score=analysis.get("total_rank_score", 8.5),
                    verification_status="Verified Internal Document",
                    content_hash=crawler.compute_hash(raw_txt)
                ))
                session.commit()
                st.success("Internal document parsed and analyzed!")

        tabs = st.tabs(["Customers", "Competitors", "Market", "Internal"])
        for tab, cat in zip(tabs, ["Customers", "Competitors", "Market", "Internal"]):
            with tab:
                cat_sources = session.query(db.Source).filter_by(company_id=active_company.id, category=cat).all()
                st.caption(f"{len(cat_sources)} sources in {cat}")
                for s in cat_sources:
                    st.markdown(f'<div class="signal-card"><span class="badge">{s.health_status}</span><b>{s.name}</b><br><a href="{s.url}" target="_blank">{s.url}</a><p style="margin-top:0.35rem;color:#cbd5e1;"><i>Why included:</i> {s.justification}</p></div>', unsafe_allow_html=True)

# --- TAB 5: SOURCE MANAGER ---
elif page == "5. Source Manager":
    st.subheader("5. Source Manager & Health")
    if not active_company:
        st.info("Create or select a company first.")
    else:
        with st.expander("➕ Manually Add Source"):
            c_cat = st.selectbox("Category", ["Customers", "Competitors", "Market", "Internal"])
            c_name = st.text_input("Source Name")
            c_url = st.text_input("Source URL")
            c_just = st.text_input("Reason for Inclusion")
            if st.button("Add Source") and c_name and c_url:
                session.add(db.Source(company_id=active_company.id, category=c_cat, name=c_name, url=c_url, justification=c_just, is_approved=True))
                session.commit()
                st.rerun()

        all_sources = session.query(db.Source).filter_by(company_id=active_company.id).all()
        for s in all_sources:
            cols = st.columns([4, 2, 1, 1])
            cols[0].markdown(f"**[{s.category}] {s.name}**  \n`{s.url}`")
            cols[1].write(f"Status: `{s.health_status}` | Approved: `{s.is_approved}`")
            if cols[2].button("Toggle", key=f"app_{s.id}"):
                s.is_approved = not s.is_approved
                session.commit()
                st.rerun()
            if cols[3].button("Delete", key=f"del_{s.id}"):
                session.delete(s)
                session.commit()
                st.rerun()

# --- TAB 6: INTELLIGENCE FEED ---
elif page == "6. Intelligence Feed":
    st.subheader("6. Ranked Intelligence Feed")
    if not active_company:
        st.info("Create or select a company first.")
    else:
        if st.button("⚡ Crawl Approved Sources & Extract Signals Now"):
            with st.spinner("Crawling approved sources, deduplicating, and ranking signals..."):
                run_weekly_brief_job(active_company.id)
                st.success("Crawl & Brief generation complete!")
                st.rerun()

        cat_filter = st.selectbox("Filter by Category", ["All", "Customers", "Competitors", "Market", "Internal"])
        query = session.query(db.SignalRecord).filter_by(company_id=active_company.id)
        if cat_filter != "All":
            query = query.filter_by(category=cat_filter)
        records = query.order_by(db.SignalRecord.total_rank_score.desc()).all()

        st.caption(f"Showing {len(records)} verified intelligence records")
        for r in records:
            type_cls = "badge-opp" if r.signal_type == "Opportunity" else ("badge-threat" if r.signal_type == "Threat" else "")
            st.markdown(f"""
            <div class="signal-card">
                <span class="badge">{r.category}</span>
                <span class="badge {type_cls}">{r.signal_type}</span>
                <span class="badge">Rank: {r.total_rank_score}/10</span>
                <h4 style="margin:0.5rem 0 0.3rem 0;">{r.title}</h4>
                <p style="color:#e2e8f0;"><b>Verified Evidence:</b> {r.evidence_snippet}</p>
                <p style="color:#94a3b8;"><b>Strategic Interpretation:</b> {r.interpretation}</p>
                <small style="color:#64748b;">Source: {r.url} | Credibility: {r.credibility_score}/10 | Relevance: {r.relevance_score}/10 | Impact: {r.impact_score}/10 | Urgency: {r.urgency_score}/10 | Status: {r.verification_status}</small>
            </div>
            """, unsafe_allow_html=True)

# --- TAB 7: MONDAY BRIEF ---
elif page == "7. Monday Brief":
    st.subheader("7. Monday Morning Executive Brief")
    if not active_company:
        st.info("Create or select a company first.")
    else:
        if st.button("📝 Generate Fresh Monday Brief from Collected Signals"):
            with st.spinner("Synthesizing 10-section executive brief..."):
                signals = session.query(db.SignalRecord).filter_by(company_id=active_company.id).order_by(db.SignalRecord.total_rank_score.desc()).limit(25).all()
                sig_dicts = [{
                    "category": x.category, "title": x.title, "url": x.url, "evidence": x.evidence_snippet,
                    "interpretation": x.interpretation, "type": x.signal_type, "rank_score": x.total_rank_score,
                    "verification": x.verification_status, "discovered_at": str(x.discovered_at)
                } for x in signals]
                md = engine.generate_monday_brief(
                    active_company.name,
                    {"summary": active_company.summary, "facts": active_company.verified_facts, "interview": active_company.interview_history},
                    sig_dicts
                )
                session.add(db.BriefReport(company_id=active_company.id, markdown_content=md))
                session.commit()
                st.rerun()

        briefs = session.query(db.BriefReport).filter_by(company_id=active_company.id).order_by(db.BriefReport.created_at.desc()).all()
        if briefs:
            selected_brief = st.selectbox("Select Brief Version", briefs, format_func=lambda b: f"Brief #{b.id} — {b.created_at.strftime('%Y-%m-%d %H:%M UTC')}")
            st.download_button("⬇️ Download Markdown Report", selected_brief.markdown_content, file_name=f"{active_company.name}_Monday_Brief.md")
            st.markdown("---")
            st.markdown(selected_brief.markdown_content)
        else:
            st.info("No briefs generated yet. Crawl sources first, then generate your brief.")

# --- TAB 8: SETTINGS & AUTOMATION ---
elif page == "8. Settings & Automation":
    st.subheader("8. Automation Schedules & Source-Health Audit")
    if not active_company:
        st.info("Create or select a company first.")
    else:
        c1, c2, c3 = st.columns(3)
        if c1.button("▶️ Run Weekly Brief Pipeline Now"):
            with st.spinner("Running full crawl + analysis + brief..."):
                run_weekly_brief_job(active_company.id)
                st.rerun()
        if c2.button("🩺 Run Monthly Source-Health Audit Now"):
            with st.spinner("Checking source URLs for dead links..."):
                run_monthly_health_audit(active_company.id)
                st.rerun()
        if c3.button("⏰ Enable Automated Cron"):
            scheduler.add_job(run_weekly_brief_job, "interval", weeks=1, args=[active_company.id], id=f"weekly_{active_company.id}", replace_existing=True)
            scheduler.add_job(run_monthly_health_audit, "interval", weeks=4, args=[active_company.id], id=f"monthly_{active_company.id}", replace_existing=True)
            st.success("Weekly Brief (every 7 days) and Monthly Audit (every 28 days) scheduled!")

        st.divider()
        st.subheader("Automation & Audit Logs")
        logs = session.query(db.AuditLog).filter_by(company_id=active_company.id).order_by(db.AuditLog.created_at.desc()).all()
        for l in logs:
            icon = "✅" if l.status == "success" else "❌"
            st.markdown(f"{icon} **[{l.job_type}]** ({l.created_at.strftime('%Y-%m-%d %H:%M')}) — {l.details}")

session.close()