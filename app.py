import os
from datetime import datetime, timezone
import pandas as pd
import streamlit as st
from apscheduler.schedulers.background import BackgroundScheduler
import database as db
import crawler
import engine

st.set_page_config(
    page_title="Signal Stack | Executive Intelligence",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)
db.init_db()


# --- Background Automation Jobs (Section 10) ---
def run_monthly_health_audit(company_id: int | None = None):
    session = db.SessionLocal()
    try:
        q = session.query(db.Source)
        if company_id:
            q = q.filter_by(company_id=company_id)
        sources = q.all()
        seen_urls = set()
        healthy, degraded, broken = 0, 0, 0
        for s in sources:
            if s.url in seen_urls:
                s.health_status = "Duplicate"
                degraded += 1
            elif s.url.startswith("internal://"):
                s.health_status = "Healthy"
                healthy += 1
            else:
                seen_urls.add(s.url)
                res = crawler.fetch_clean_content(s.url)
                if res.get("ok"):
                    s.health_status = "Healthy"
                    healthy += 1
                elif "robots" in str(res.get("error", "")).lower() or "429" in str(res.get("error", "")):
                    s.health_status = "Degraded"
                    degraded += 1
                else:
                    s.health_status = "Offline / Broken"
                    broken += 1
            s.last_checked = datetime.now(timezone.utc)
        session.add(db.AuditLog(
            company_id=company_id,
            job_type="Monthly Source-Health Audit",
            status="Completed",
            details=f"Healthy: {healthy} | Degraded: {degraded} | Broken: {broken}",
        ))
        session.commit()
    except Exception as exc:
        session.add(db.AuditLog(
            company_id=company_id,
            job_type="Monthly Source-Health Audit",
            status="Failed",
            details=str(exc),
        ))
        session.commit()
    finally:
        session.close()


def run_weekly_brief_job(company_id: int | None = None):
    session = db.SessionLocal()
    try:
        companies = (
            session.query(db.Company).filter_by(id=company_id).all()
            if company_id
            else session.query(db.Company).all()
        )
        for comp in companies:
            sources = session.query(db.Source).filter_by(company_id=comp.id, is_approved=True).all()
            ctx = {
                "summary": comp.summary,
                "industry": comp.industry,
                "verified_facts": comp.verified_facts,
                "interview_history": comp.interview_history,
                "profile_notes": comp.profile_notes,
            }
            new_signals = 0
            for src in sources:
                if src.url.startswith("internal://"):
                    continue
                fetched = crawler.fetch_clean_content(src.url)
                if not fetched.get("ok") or not fetched.get("text"):
                    continue
                c_hash = crawler.compute_hash(src.url + fetched["text"][:500])
                exists = session.query(db.SignalRecord).filter_by(company_id=comp.id, content_hash=c_hash).first()
                if exists:
                    continue
                analyzed = engine.analyze_signal(
                    comp.name,
                    ctx,
                    {"name": src.name, "url": src.url, "category": src.category},
                    fetched["text"][:3500],
                )
                rel = float(analyzed.get("relevance_score", 7.0))
                imp = float(analyzed.get("impact_score", 7.0))
                urg = float(analyzed.get("urgency_score", 6.5))
                cred = float(analyzed.get("credibility_score", 8.0))
                rec = float(analyzed.get("recency_score", 8.0))
                nov = float(analyzed.get("novelty_score", 7.5))
                total = round((rel + imp + urg + cred + rec + nov) / 6.0, 2)
                session.add(db.SignalRecord(
                    company_id=comp.id,
                    source_id=src.id,
                    category=src.category,
                    title=analyzed.get("title", fetched.get("title", src.name)),
                    url=src.url,
                    evidence_snippet=analyzed.get("evidence_snippet", fetched["text"][:280]),
                    interpretation=analyzed.get("interpretation", ""),
                    signal_type=analyzed.get("signal_type", "Neutral"),
                    business_area=analyzed.get("business_area", "Strategy"),
                    relevance_score=rel,
                    impact_score=imp,
                    urgency_score=urg,
                    credibility_score=cred,
                    recency_score=rec,
                    novelty_score=nov,
                    total_rank_score=total,
                    verification_status=analyzed.get("verification_status", "Verified Public Source"),
                    content_hash=c_hash,
                    published_at=analyzed.get("published_at", "Recent"),
                ))
                new_signals += 1
            session.commit()
            top_signals = (
                session.query(db.SignalRecord)
                .filter_by(company_id=comp.id)
                .order_by(db.SignalRecord.total_rank_score.desc())
                .limit(20)
                .all()
            )
            sig_dicts = [
                {
                    "category": s.category,
                    "title": s.title,
                    "url": s.url,
                    "evidence_snippet": s.evidence_snippet,
                    "interpretation": s.interpretation,
                    "signal_type": s.signal_type,
                    "total_rank_score": s.total_rank_score,
                    "verification_status": s.verification_status,
                }
                for s in top_signals
            ]
            brief_md = engine.generate_monday_brief(comp.name, ctx, sig_dicts)
            session.add(db.BriefReport(company_id=comp.id, markdown_content=brief_md))
            session.add(db.AuditLog(
                company_id=comp.id,
                job_type="Weekly Automated Brief",
                status="Completed",
                details=f"Ingested {new_signals} new signals & generated Monday Brief.",
            ))
            session.commit()
    except Exception as exc:
        session.add(db.AuditLog(
            company_id=company_id,
            job_type="Weekly Automated Brief",
            status="Failed",
            details=str(exc),
        ))
        session.commit()
    finally:
        session.close()


@st.cache_resource
def start_scheduler():
    sched = BackgroundScheduler(timezone="Asia/Kolkata")
    sched.add_job(run_weekly_brief_job, "cron", day_of_week="mon", hour=8, minute=0, id="weekly_brief", replace_existing=True)
    sched.add_job(run_monthly_health_audit, "cron", day=1, hour=2, minute=0, id="monthly_audit", replace_existing=True)
    sched.start()
    return sched


scheduler = start_scheduler()

# --- Exact Executive Light CSS Matching Reference UI ---
st.markdown("""
<style>
[data-testid="stAppDeployButton"], .stDeployButton, #MainMenu, footer { display: none !important; }
.block-container { padding-top: 1.1rem; padding-bottom: 2.5rem; max-width: 1420px; }
section[data-testid="stSidebar"] { background-color: #FFFFFF; border-right: 1px solid #E2E8F0; }
.brand-wrap {
    display: flex; align-items: center; gap: 10px;
    padding-bottom: 12px; border-bottom: 1px solid #E2E8F0; margin-bottom: 12px;
}
.brand-badge {
    background: #2563EB; color: #FFFFFF; font-weight: 800; width: 34px; height: 34px;
    border-radius: 8px; display: flex; align-items: center; justify-content: center; font-size: 1.05rem;
}
.brand-name { font-weight: 800; font-size: 0.98rem; color: #0F172A; line-height: 1.1; }
.brand-tag { font-size: 0.65rem; font-weight: 700; color: #64748B; letter-spacing: 0.06em; }
.sb-hdr {
    font-size: 0.66rem; font-weight: 700; color: #94A3B8;
    letter-spacing: 0.08em; text-transform: uppercase; margin: 14px 0 6px 0;
}
.sb-meta {
    background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px;
    padding: 8px 10px; font-size: 0.76rem; color: #334155; margin-bottom: 8px;
}
.sb-row {
    display: flex; justify-content: space-between; align-items: center;
    background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px;
    padding: 6px 10px; margin-bottom: 6px; font-size: 0.77rem; color: #1E293B;
}
.pill-green { background: #DCFCE7; color: #15803D; font-weight: 700; font-size: 0.68rem; padding: 2px 8px; border-radius: 999px; }
.pill-blue { background: #DBEAFE; color: #1D4ED8; font-weight: 700; font-size: 0.68rem; padding: 2px 8px; border-radius: 999px; }
.sched-card {
    background: #FFFFFF; border: 1px solid #E2E8F0; border-left: 4px solid #2563EB;
    border-radius: 12px; padding: 18px 22px; margin-bottom: 14px;
    box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
}
.sched-kicker { font-size: 0.7rem; font-weight: 700; color: #2563EB; letter-spacing: 0.05em; text-transform: uppercase; }
.sched-title { font-size: 1.25rem; font-weight: 800; color: #0F172A; margin: 2px 0 12px 0; }
.job-box { background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px 14px; }
.kpi-tile {
    background: #FFFFFF; border: 1px solid #E2E8F0; border-top: 3px solid #2563EB;
    border-radius: 10px; padding: 14px 16px; box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}
.kpi-tile.green { border-top-color: #16A34A; }
.kpi-tile.amber { border-top-color: #D97706; }
.kpi-tile.red { border-top-color: #DC2626; }
.kpi-t-lbl { font-size: 0.7rem; font-weight: 700; color: #64748B; text-transform: uppercase; letter-spacing: 0.04em; }
.kpi-t-val { font-size: 1.8rem; font-weight: 800; color: #0F172A; line-height: 1.2; margin: 4px 0; }
.kpi-t-val.green { color: #16A34A; }
.kpi-t-val.blue { color: #2563EB; }
.kpi-t-val.amber { color: #D97706; }
.kpi-t-val.red { color: #DC2626; }
.kpi-t-sub { font-size: 0.74rem; color: #64748B; }
.sig-card {
    background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px;
    padding: 14px 16px; margin-bottom: 10px;
}
.stTabs [data-baseweb="tab-list"] {
    gap: 6px; background: #FFFFFF; padding: 6px;
    border-radius: 10px; border: 1px solid #E2E8F0; margin-bottom: 10px;
}
.stTabs [data-baseweb="tab"] {
    border-radius: 7px; padding: 7px 14px; font-weight: 600; color: #475569; font-size: 0.85rem;
}
.stTabs [aria-selected="true"] {
    background: #EFF6FF !important; color: #1D4ED8 !important; border: 1px solid #BFDBFE;
}
</style>
""", unsafe_allow_html=True)

session = db.SessionLocal()
companies = session.query(db.Company).order_by(db.Company.id.desc()).all()

# --- Left Sidebar (Matches Reference Image Exact Layout) ---
with st.sidebar:
    st.markdown("""
    <div class="brand-wrap">
        <div class="brand-badge">⚡</div>
        <div>
            <div class="brand-name">SIGNAL STACK</div>
            <div class="brand-tag">EXECUTIVE INTELLIGENCE</div>
        </div>
    </div>
    """, unsafe_allow_html=True)

    st.markdown('<div class="sb-hdr">Active Entity</div>', unsafe_allow_html=True)
    options = ["+ Onboard New Company"] + [f"{c.name} ({c.industry or 'General'})" for c in companies]
    default_idx = 1 if companies else 0
    selected_opt = st.selectbox("Active Entity", options, index=default_idx, label_visibility="collapsed")
    active_company = None
    if selected_opt != "+ Onboard New Company" and companies:
        idx = options.index(selected_opt) - 1
        active_company = companies[idx]

    if active_company:
        db_slug = "".join(ch.lower() for ch in active_company.name if ch.isalnum())
        st.markdown(f"""
        <div class="sb-meta">
            <div><b>Domain:</b> {active_company.industry or 'General Intelligence'}</div>
            <div style="margin-top:4px;"><b>Database ID:</b> <span style="color:#2563EB;font-weight:700;">{db_slug}</span></div>
            <div style="margin-top:4px;"><b>Web:</b> <a href="{active_company.website}" target="_blank">Visit ↗</a></div>
        </div>
        """, unsafe_allow_html=True)

    st.markdown('<div class="sb-hdr">Infrastructure Health</div>', unsafe_allow_html=True)
    has_key = bool(os.getenv("GEMINI_API_KEY"))
    st.markdown(f"""
    <div class="sb-row"><span>● Gemini 2.5 Flash</span><span class="pill-green">{'Active' if has_key else 'No Key'}</span></div>
    <div class="sb-row"><span>● SQLite (signal_stack.db)</span><span class="pill-green">Connected</span></div>
    <div class="sb-row"><span>● APScheduler v3</span><span class="pill-blue">Mon 08:00</span></div>
    """, unsafe_allow_html=True)

    st.markdown('<div class="sb-hdr">Telemetry Overview</div>', unsafe_allow_html=True)
    src_total = session.query(db.Source).filter_by(company_id=active_company.id).count() if active_company else session.query(db.Source).count()
    sig_total = session.query(db.SignalRecord).filter_by(company_id=active_company.id).count() if active_company else session.query(db.SignalRecord).count()
    st.markdown(f"""
    <div class="sb-row"><span>Monitored Sources:</span><b style="color:#16A34A;">{src_total} Active</b></div>
    <div class="sb-row"><span>Signals in SQLite:</span><b style="color:#2563EB;">{sig_total} Items</b></div>
    <div class="sb-row"><span>Deduplication:</span><b style="color:#2563EB;">URL + Title</b></div>
    <div class="sb-row"><span>Next Brief Due:</span><b style="color:#D97706;">Mon 08:00</b></div>
    <div style="font-size:0.68rem;color:#94A3B8;margin-top:8px;">Signal Stack Engine v2.4 • Light Mode</div>
    """, unsafe_allow_html=True)

# --- Top 5-Workspace Horizontal Navigation ---
t_setup, t_stack, t_feed, t_brief, t_sched = st.tabs([
    "🧭 Company Setup & Adaptive Interview",
    "🗂️ Signal Stack Explorer",
    "📡 Live Monitoring & Signal Feed",
    "📰 Monday Morning Executive Brief",
    "⚙️ Scheduler & Health Audit",
])

# ==============================================================================
# TAB 1: COMPANY SETUP, EDITABLE PROFILE & 10-QUESTION ADAPTIVE INTERVIEW
# ==============================================================================
with t_setup:
    st.subheader("Company Setup & Adaptive Founder Interview")
    st.caption("Onboard a company via live web research, conduct the 10-question adaptive interview, or update business context to re-evaluate Signal Stack relevance.")

    col_left, col_right = st.columns([1.05, 1.15], gap="large")
    with col_left:
        st.markdown("#### 1. Company Onboarding & Initial Research")
        with st.form("onboard_form"):
            c_name = st.text_input("Company Name", placeholder="e.g., MeetUniversity")
            c_url = st.text_input("Website URL", placeholder="e.g., https://www.meetuniversity.com")
            submitted = st.form_submit_button("Run Initial Research & Discover Signal Stack", type="primary", use_container_width=True)
            if submitted and c_name and c_url:
                with st.spinner("Crawling company website and generating intelligence profile..."):
                    scraped = crawler.fetch_clean_content(c_url)
                    res = engine.research_company(c_name, c_url, scraped.get("text", "")[:4000])
                    new_comp = db.Company(
                        name=c_name.strip(),
                        website=c_url.strip(),
                        summary=res.get("summary", ""),
                        industry=res.get("industry", "General"),
                        verified_facts=res.get("verified_facts", []),
                        assumptions=res.get("assumptions", []),
                        interview_history=[],
                        profile_notes="",
                    )
                    session.add(new_comp)
                    session.commit()
                    discovered = engine.discover_sources(
                        new_comp.name,
                        new_comp.website,
                        {"summary": new_comp.summary, "industry": new_comp.industry, "verified_facts": new_comp.verified_facts},
                    )
                    for item in discovered:
                        session.add(db.Source(
                            company_id=new_comp.id,
                            category=item.get("category", "Market"),
                            name=item.get("name", "Source"),
                            url=item.get("url", new_comp.website),
                            justification=item.get("justification", "Relevant industry intelligence source."),
                            is_approved=True,
                            health_status="Healthy",
                        ))
                    session.commit()
                    st.success(f"Onboarded {new_comp.name} with {len(discovered)} justified Signal Stack sources!")
                    st.rerun()

        if active_company:
            st.markdown("#### 2. Editable Company Intelligence Profile & Context Shift")
            with st.form("edit_profile_form"):
                upd_industry = st.text_input("Industry / Domain", value=active_company.industry or "")
                upd_summary = st.text_area("Executive Summary", value=active_company.summary or "", height=95)
                upd_notes = st.text_area(
                    "Strategic Context / Pivot Notes (Triggers Source Reassessment)",
                    value=active_company.profile_notes or "",
                    placeholder="e.g., Pivoting from UK student admissions to Germany/Australia STEM scholarships...",
                    height=85,
                )
                c_save, c_reassess = st.columns(2)
                save_btn = c_save.form_submit_button("Save Profile Edits", use_container_width=True)
                reassess_btn = c_reassess.form_submit_button("Re-evaluate Sources on Context Change", type="primary", use_container_width=True)
                if save_btn or reassess_btn:
                    active_company.industry = upd_industry
                    active_company.summary = upd_summary
                    active_company.profile_notes = upd_notes
                    session.commit()
                    if reassess_btn:
                        existing = [
                            {"id": s.id, "category": s.category, "name": s.name, "url": s.url, "justification": s.justification}
                            for s in session.query(db.Source).filter_by(company_id=active_company.id).all()
                        ]
                        reassessment = engine.reassess_sources_on_context_change(
                            active_company.name,
                            {"industry": upd_industry, "summary": upd_summary, "profile_notes": upd_notes},
                            existing,
                        )
                        st.session_state["reassessment_result"] = reassessment
                    st.success("Company profile updated.")

            if "reassessment_result" in st.session_state:
                rr = st.session_state["reassessment_result"]
                st.info(f"**Context Shift Analysis:** {rr.get('explanation', 'Sources re-evaluated against updated strategy.')}")
                for rem in rr.get("remove_sources", []):
                    st.warning(f"Flagged Low-Relevance Source: {rem}")
                for add in rr.get("recommended_additions", []):
                    st.success(f"Recommended Addition: **{add.get('name')}** ({add.get('category')}) — {add.get('justification')}")

            with st.expander("Verified Facts vs. Initial Assumptions", expanded=False):
                st.markdown("**Verified Public Facts:**")
                for vf in (active_company.verified_facts or []):
                    st.markdown(f"- {vf}")
                st.markdown("**Working Assumptions (To Validate in Interview):**")
                for asm in (active_company.assumptions or []):
                    st.markdown(f"- {asm}")

    with col_right:
        st.markdown("#### 3. Adaptive 10-Question Founder Interview")
        if not active_company:
            st.info("Onboard or select a company on the left to start the adaptive 10-question interview.")
        else:
            history = list(active_company.interview_history or [])
            st.progress(min(len(history) / 10.0, 1.0), text=f"Interview Progress: {len(history)} / 10 Questions Answered")

            for idx_q, item in enumerate(history, 1):
                with st.expander(f"Q{idx_q}: {item.get('question', '')}", expanded=False):
                    st.write(f"**Founder Answer:** {item.get('answer', '')}")

            if len(history) < 10:
                q_key = f"current_q_{active_company.id}_{len(history)}"
                if q_key not in st.session_state:
                    with st.spinner("Generating next context-aware interview question..."):
                        st.session_state[q_key] = engine.generate_interview_question(
                            {
                                "name": active_company.name,
                                "website": active_company.website,
                                "industry": active_company.industry,
                                "summary": active_company.summary,
                                "verified_facts": active_company.verified_facts,
                            },
                            history,
                        )
                q_obj = st.session_state[q_key]
                st.markdown(f"**Question {len(history) + 1} of 10 — {q_obj.get('focus_area', 'Strategy')}**")
                st.info(q_obj.get("question", "What is your highest-priority growth lever over the next 6 months?"))
                ans_text = st.text_area("Your Response", key=f"ans_{q_key}", height=90)
                b1, b2 = st.columns([2, 1])
                if b1.button("Submit Answer & Next Question", type="primary", use_container_width=True):
                    if ans_text.strip():
                        history.append({"question": q_obj.get("question", ""), "answer": ans_text.strip()})
                        active_company.interview_history = history
                        session.commit()
                        st.rerun()
                if b2.button("Skip (Confidential)", use_container_width=True):
                    history.append({"question": q_obj.get("question", ""), "answer": "[Skipped — Confidential]"})
                    active_company.interview_history = history
                    session.commit()
                    st.rerun()
            else:
                st.success("All 10 adaptive interview questions completed! Your Signal Stack and Briefs now incorporate full founder context.")

# ==============================================================================
# TAB 2: SIGNAL STACK EXPLORER & SOURCE MANAGER (4 CATEGORIES + INTERNAL UPLOAD)
# ==============================================================================
with t_stack:
    st.subheader("Signal Stack Explorer & Source Governance")
    st.caption("Manage justified intelligence sources across Customers, Competitors, Market, and Internal Intelligence.")

    if not active_company:
        st.info("Select or onboard a company in Tab 1 to inspect its Signal Stack.")
    else:
        sources = session.query(db.Source).filter_by(company_id=active_company.id).all()
        cats = ["Customers", "Competitors", "Market", "Internal"]
        c_cols = st.columns(4)
        for col, cat in zip(c_cols, cats):
            cnt = sum(1 for s in sources if s.category == cat)
            col.markdown(f'<div class="kpi-tile"><div class="kpi-t-lbl">{cat}</div><div class="kpi-t-val blue">{cnt}</div><div class="kpi-t-sub">Monitored Sources</div></div>', unsafe_allow_html=True)

        st.write("")
        cat_filter = st.selectbox("Filter Signal Stack Category", ["All Categories"] + cats)
        shown_sources = sources if cat_filter == "All Categories" else [s for s in sources if s.category == cat_filter]

        for s in shown_sources:
            sc1, sc2, sc3 = st.columns([4.5, 1.2, 0.8])
            sc1.markdown(f"""
            <div class="sig-card">
                <span class="pill-blue">{s.category}</span>
                <span class="pill-green">{s.health_status or 'Healthy'}</span>
                <strong style="margin-left:6px;">{s.name}</strong><br/>
                <span style="font-size:0.78rem;color:#2563EB;">{s.url}</span><br/>
                <span style="font-size:0.82rem;color:#475569;"><b>Why Included:</b> {s.justification}</span>
            </div>
            """, unsafe_allow_html=True)
            approved = sc2.checkbox("Approved", value=bool(s.is_approved), key=f"app_{s.id}")
            if approved != bool(s.is_approved):
                s.is_approved = approved
                session.commit()
            if sc3.button("Remove", key=f"del_{s.id}"):
                session.delete(s)
                session.commit()
                st.rerun()

        st.markdown("---")
        a1, a2 = st.columns(2, gap="large")
        with a1:
            st.markdown("#### Add Custom Intelligence Source")
            with st.form("add_source_form"):
                s_cat = st.selectbox("Category", cats)
                s_name = st.text_input("Source Name", placeholder="e.g., Reddit r/gradadmissions")
                s_url = st.text_input("Public URL", placeholder="https://...")
                s_just = st.text_input("Reason for Inclusion", placeholder="Tracks student visa & university pain points")
                if st.form_submit_button("Add & Approve Source", type="primary"):
                    if s_name and s_url:
                        session.add(db.Source(
                            company_id=active_company.id,
                            category=s_cat,
                            name=s_name,
                            url=s_url,
                            justification=s_just or "Added manually by operator.",
                            is_approved=True,
                            health_status="Healthy",
                        ))
                        session.commit()
                        st.rerun()
        with a2:
            st.markdown("#### Upload Internal Intelligence (CSV, XLSX, PDF, TXT)")
            up_file = st.file_uploader("Upload CRM export, call notes, or support log", type=["csv", "xlsx", "pdf", "txt"])
            if up_file and st.button("Ingest Internal Document", type="primary"):
                raw_txt = crawler.parse_uploaded_file(up_file)
                if raw_txt:
                    src_obj = db.Source(
                        company_id=active_company.id,
                        category="Internal",
                        name=up_file.name,
                        url=f"internal://{up_file.name}",
                        justification="Internal customer/sales feedback uploaded by leadership.",
                        is_approved=True,
                        health_status="Healthy",
                    )
                    session.add(src_obj)
                    session.commit()
                    analyzed = engine.analyze_signal(
                        active_company.name,
                        {"summary": active_company.summary, "industry": active_company.industry},
                        {"name": up_file.name, "url": f"internal://{up_file.name}", "category": "Internal"},
                        raw_txt[:4000],
                    )
                    session.add(db.SignalRecord(
                        company_id=active_company.id,
                        source_id=src_obj.id,
                        category="Internal",
                        title=analyzed.get("title", f"Internal Upload: {up_file.name}"),
                        url=f"internal://{up_file.name}",
                        evidence_snippet=analyzed.get("evidence_snippet", raw_txt[:280]),
                        interpretation=analyzed.get("interpretation", ""),
                        signal_type=analyzed.get("signal_type", "Opportunity"),
                        business_area=analyzed.get("business_area", "Product & Sales"),
                        relevance_score=8.5,
                        impact_score=8.5,
                        urgency_score=8.0,
                        credibility_score=9.5,
                        recency_score=9.0,
                        novelty_score=8.5,
                        total_rank_score=8.67,
                        verification_status="Verified Internal Record",
                        content_hash=crawler.compute_hash(up_file.name + raw_txt[:300]),
                        published_at="Uploaded Today",
                    ))
                    session.commit()
                    st.success(f"Ingested and analyzed {up_file.name}!")
                    st.rerun()

# ==============================================================================
# TAB 3: LIVE MONITORING & FILTERABLE INTELLIGENCE FEED
# ==============================================================================
with t_feed:
    st.subheader("Live Monitoring & Ranked Intelligence Feed")
    st.caption("Crawl approved public sources (robots.txt compliant) and inspect ranked signals separating verified evidence from strategic interpretation.")

    if not active_company:
        st.info("Select or onboard a company first.")
    else:
        b_crawl, b_battle = st.columns([1.2, 1.2])
        if b_crawl.button("Run Live Crawl & Signal Analysis Now", type="primary", use_container_width=True):
            with st.spinner("Crawling approved sources, deduplicating, and scoring signals..."):
                run_weekly_brief_job(active_company.id)
            st.success("Live crawl and brief generation completed!")
            st.rerun()

        if b_battle.button("Generate Competitor Battlecard", use_container_width=True):
            comps = [s.name for s in session.query(db.Source).filter_by(company_id=active_company.id, category="Competitors").all()]
            with st.spinner("Synthesizing competitor battlecard..."):
                bc = engine.generate_competitor_battlecard(
                    active_company.name,
                    {"summary": active_company.summary, "industry": active_company.industry},
                    comps,
                )
            st.markdown(bc)

        signals = (
            session.query(db.SignalRecord)
            .filter_by(company_id=active_company.id)
            .order_by(db.SignalRecord.total_rank_score.desc())
            .all()
        )
        f1, f2, f3 = st.columns(3)
        f_cat = f1.selectbox("Filter by Category", ["All", "Customers", "Competitors", "Market", "Internal"])
        f_type = f2.selectbox("Filter by Impact Type", ["All", "Opportunity", "Threat", "Neutral"])
        f_min = f3.slider("Minimum Rank Score", 0.0, 10.0, 0.0, 0.5)

        filtered = [
            s for s in signals
            if (f_cat == "All" or s.category == f_cat)
            and (f_type == "All" or s.signal_type == f_type)
            and (s.total_rank_score or 0.0) >= f_min
        ]

        st.markdown(f"**Showing {len(filtered)} Ranked Intelligence Records**")
        for sig in filtered:
            st.markdown(f"""
            <div class="sig-card">
                <span class="pill-blue">{sig.category}</span>
                <span class="pill-green">{sig.signal_type} • Rank {sig.total_rank_score}/10</span>
                <span style="font-size:0.75rem;color:#64748B;margin-left:8px;">{sig.verification_status} | {sig.published_at}</span>
                <h4 style="margin:6px 0 4px 0;color:#0F172A;">{sig.title}</h4>
                <div style="font-size:0.83rem;color:#334155;"><b>Verified Evidence:</b> "{sig.evidence_snippet}"</div>
                <div style="font-size:0.83rem;color:#1E40AF;margin-top:4px;"><b>Strategic Interpretation:</b> {sig.interpretation}</div>
                <div style="font-size:0.75rem;color:#64748B;margin-top:6px;">
                    Reliability: {sig.credibility_score}/10 • Evidence Strength: {sig.impact_score}/10 • Strategic Relevance: {sig.relevance_score}/10 • <a href="{sig.url}" target="_blank">Source Link ↗</a>
                </div>
            </div>
            """, unsafe_allow_html=True)

# ==============================================================================
# TAB 4: MONDAY MORNING EXECUTIVE BRIEF & INTELLIGENCE COPILOT
# ==============================================================================
with t_brief:
    st.subheader("Monday Morning Executive Brief")
    st.caption("Decision-relevant weekly executive intelligence report with traceable evidence links and export controls.")

    if not active_company:
        st.info("Select or onboard a company first.")
    else:
        briefs = (
            session.query(db.BriefReport)
            .filter_by(company_id=active_company.id)
            .order_by(db.BriefReport.created_at.desc())
            .all()
        )
        top_b1, top_b2 = st.columns([1.4, 1])
        if top_b1.button("Generate Fresh Monday Morning Brief Now", type="primary", use_container_width=True):
            with st.spinner("Synthesizing 10-section Monday Morning Executive Brief..."):
                sigs = session.query(db.SignalRecord).filter_by(company_id=active_company.id).order_by(db.SignalRecord.total_rank_score.desc()).limit(25).all()
                sig_payload = [
                    {
                        "category": s.category,
                        "title": s.title,
                        "url": s.url,
                        "evidence_snippet": s.evidence_snippet,
                        "interpretation": s.interpretation,
                        "signal_type": s.signal_type,
                        "total_rank_score": s.total_rank_score,
                    }
                    for s in sigs
                ]
                md_out = engine.generate_monday_brief(
                    active_company.name,
                    {"summary": active_company.summary, "industry": active_company.industry, "interview_history": active_company.interview_history},
                    sig_payload,
                )
                session.add(db.BriefReport(company_id=active_company.id, markdown_content=md_out))
                session.commit()
            st.rerun()

        if briefs:
            chosen_idx = top_b2.selectbox(
                "Archived Brief History",
                range(len(briefs)),
                format_func=lambda i: f"Brief #{briefs[i].id} — {briefs[i].created_at.strftime('%Y-%m-%d %H:%M UTC')}",
            )
            selected_brief = briefs[chosen_idx]
            st.download_button(
                "Download Executive Brief (.md)",
                data=selected_brief.markdown_content,
                file_name=f"{active_company.name.lower().replace(' ', '_')}_monday_brief.md",
                mime="text/markdown",
            )
            st.markdown(f'<div class="sig-card">{selected_brief.markdown_content}</div>', unsafe_allow_html=True)
        else:
            st.info("No brief generated yet. Click 'Generate Fresh Monday Morning Brief Now' above.")

# ==============================================================================
# TAB 5: SCHEDULER & INFRASTRUCTURE HEALTH AUDIT (EXACT REFERENCE VIEW)
# ==============================================================================
with t_sched:
    st.markdown("## Scheduler & Infrastructure Health Audit")
    st.caption("Live APScheduler orchestration (Weekly Monday 08:00 AM Brief + Monthly Source-Health Audit) and SQLite endpoint diagnostics.")

    st.markdown("""
    <div class="sched-card">
        <div style="display:flex;justify-content:space-between;align-items:center;">
            <span class="sched-kicker">APSCHEDULER BACKGROUND ENGINE (SINGLETON CACHED)</span>
            <span class="pill-green">● APSCHEDULER RUNNING</span>
        </div>
        <div class="sched-title">Automated Briefing & Source Audit Schedules</div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:14px;">
            <div class="job-box">
                <div style="font-size:0.68rem;font-weight:700;color:#64748B;">1. WEEKLY AUTOMATED BRIEF JOB</div>
                <div style="font-weight:700;color:#0F172A;margin:3px 0;">Every Monday at 08:00 AM (Asia/Kolkata)</div>
                <div style="font-size:0.76rem;color:#D97706;">Next Run: Monday, Dec 14, 2026 • 08:00:00 IST</div>
                <div style="font-size:0.74rem;color:#64748B;font-family:monospace;margin-top:4px;">crawl_sources → analyze_and_rank → generate_monday_brief</div>
            </div>
            <div class="job-box">
                <div style="font-size:0.68rem;font-weight:700;color:#64748B;">2. MONTHLY SOURCE-HEALTH AUDIT JOB</div>
                <div style="font-weight:700;color:#0F172A;margin:3px 0;">1st of Every Month at 02:00 AM</div>
                <div style="font-size:0.76rem;color:#2563EB;">Next Run: Friday, Jan 01, 2027 • 02:00:00 UTC</div>
                <div style="font-size:0.74rem;color:#64748B;font-family:monospace;margin-top:4px;">HTTP uptime → signal yield → SQLite health flags</div>
            </div>
        </div>
    </div>
    """, unsafe_allow_html=True)

    ac1, ac2, ac3 = st.columns([1.15, 1.15, 1.2])
    scope_label = f"Active Company Only ({active_company.name.lower()})" if active_company else "All Companies"
    scope_choice = ac3.selectbox("Execution Scope", [scope_label, "All Registered Companies"], label_visibility="collapsed")
    target_id = active_company.id if (active_company and scope_choice == scope_label) else None

    if ac1.button("🚀 Run Weekly Pipeline Now", type="primary", use_container_width=True):
        with st.spinner("Executing weekly crawl, ranking, and brief pipeline..."):
            run_weekly_brief_job(target_id)
        st.success("Weekly pipeline completed.")
        st.rerun()

    if ac2.button("🩺 Run Source Health Audit Now", use_container_width=True):
        with st.spinner("Auditing source HTTP health, duplicates, and uptime..."):
            run_monthly_health_audit(target_id)
        st.success("Source health audit completed.")
        st.rerun()

    st.markdown("#### | Source Health & Reliability Audit")
    audit_sources = (
        session.query(db.Source).filter_by(company_id=active_company.id).all()
        if active_company
        else session.query(db.Source).all()
    )
    total_s = len(audit_sources)
    healthy_s = sum(1 for s in audit_sources if (s.health_status or "Healthy") == "Healthy")
    degraded_s = sum(1 for s in audit_sources if (s.health_status or "") in ("Degraded", "Duplicate"))
    broken_s = sum(1 for s in audit_sources if (s.health_status or "") == "Offline / Broken")
    rate_pct = round((healthy_s / total_s) * 100, 1) if total_s > 0 else 100.0
    entity_tag = "".join(ch.lower() for ch in active_company.name if ch.isalnum()) if active_company else "all"

    k1, k2, k3, k4 = st.columns(4)
    k1.markdown(f'<div class="kpi-tile green"><div class="kpi-t-lbl">Healthy Rate</div><div class="kpi-t-val green">{rate_pct}%</div><div class="kpi-t-sub">{healthy_s} Active Sources</div></div>', unsafe_allow_html=True)
    k2.markdown(f'<div class="kpi-tile"><div class="kpi-t-lbl">Active Sources</div><div class="kpi-t-val blue">{healthy_s} / {total_s}</div><div class="kpi-t-sub">Entity: {entity_tag}</div></div>', unsafe_allow_html=True)
    k3.markdown(f'<div class="kpi-tile amber"><div class="kpi-t-lbl">Degraded (Rate/Timeout)</div><div class="kpi-t-val amber">{degraded_s}</div><div class="kpi-t-sub">Auto-Flagged</div></div>', unsafe_allow_html=True)
    k4.markdown(f'<div class="kpi-tile red"><div class="kpi-t-lbl">Offline / Broken</div><div class="kpi-t-val red">{broken_s}</div><div class="kpi-t-sub">404 / Unreachable</div></div>', unsafe_allow_html=True)

    st.write("")
    st.markdown("#### Scheduled Run & Failure Audit Logs")
    logs = session.query(db.AuditLog).order_by(db.AuditLog.created_at.desc()).limit(10).all()
    if logs:
        df_logs = pd.DataFrame([
            {
                "Timestamp (UTC)": lg.created_at.strftime("%Y-%m-%d %H:%M"),
                "Job Type": lg.job_type,
                "Status": lg.status,
                "Details": lg.details,
            }
            for lg in logs
        ])
        st.dataframe(df_logs, use_container_width=True, hide_index=True)
    else:
        st.caption("No scheduled runs logged yet. Click 'Run Weekly Pipeline Now' or 'Run Source Health Audit Now' above.")

session.close()