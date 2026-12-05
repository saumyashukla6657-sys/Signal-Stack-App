import os
from datetime import datetime
from sqlalchemy import create_engine, Column, Integer, String, Text, Float, Boolean, DateTime, ForeignKey, JSON
from sqlalchemy.orm import declarative_base, sessionmaker

DATABASE_URL = "sqlite:///./signal_stack.db"
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

class Company(Base):
    __tablename__ = "companies"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    website = Column(String, nullable=False)
    summary = Column(Text, default="")
    industry = Column(String, default="")
    verified_facts = Column(JSON, default=list)
    assumptions = Column(JSON, default=list)
    interview_history = Column(JSON, default=list)
    profile_notes = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow)

class Source(Base):
    __tablename__ = "sources"
    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"))
    category = Column(String)
    name = Column(String)
    url = Column(String)
    justification = Column(Text)
    is_approved = Column(Boolean, default=True)
    health_status = Column(String, default="healthy")
    last_checked = Column(DateTime, nullable=True)

class SignalRecord(Base):
    __tablename__ = "signals"
    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"))
    source_id = Column(Integer, ForeignKey("sources.id"), nullable=True)
    category = Column(String)
    title = Column(String)
    url = Column(String)
    evidence_snippet = Column(Text)
    interpretation = Column(Text)
    signal_type = Column(String)
    business_area = Column(String, default="General")
    relevance_score = Column(Float, default=0.0)
    impact_score = Column(Float, default=0.0)
    urgency_score = Column(Float, default=0.0)
    credibility_score = Column(Float, default=0.0)
    recency_score = Column(Float, default=0.0)
    novelty_score = Column(Float, default=0.0)
    total_rank_score = Column(Float, default=0.0)
    verification_status = Column(String, default="Verified Public Source")
    content_hash = Column(String, index=True)
    published_at = Column(String, default="Recent")
    discovered_at = Column(DateTime, default=datetime.utcnow)

class BriefReport(Base):
    __tablename__ = "briefs"
    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"))
    markdown_content = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)

class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"))
    job_type = Column(String)
    status = Column(String)
    details = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)

def init_db():
    Base.metadata.create_all(bind=engine)