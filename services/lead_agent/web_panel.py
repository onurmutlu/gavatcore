"""Showgirl Lead Detection & Sales Outreach Web Management Panel.

Provides FastAPI REST endpoints and a modern, high-aesthetic dark mode web dashboard
for real-time lead monitoring, one-click DM pitching, simulation testing, and template management.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from services.lead_agent.lead_db import LeadDatabase
from services.lead_agent.lead_detector import ShowgirlLeadDetector
from services.lead_agent.outreach_agent import ShowgirlOutreachAgent

logger = logging.getLogger("gavatcore.lead_agent.panel")

app = FastAPI(
    title="GavatCore Showgirl Lead & Sales Automation Panel",
    description="Gruplarda şovcu/model tespit ve otomatik yazılım satış paneli",
    version="1.0.0",
)

db = LeadDatabase()
detector = ShowgirlLeadDetector()
outreach = ShowgirlOutreachAgent(db=db, detector=detector)


# --- Pydantic Request Models ---
class StatusUpdateRequest(BaseModel):
    status: str
    notes: Optional[str] = None


class SendDMRequest(BaseModel):
    lead_id: int
    custom_message: Optional[str] = None


class TemplateUpdateRequest(BaseModel):
    template_id: str
    body: str
    subject: Optional[str] = None


class SettingUpdateRequest(BaseModel):
    key: str
    value: str


class SimulateMessageRequest(BaseModel):
    text: str
    username: Optional[str] = None
    first_name: Optional[str] = None
    group_title: Optional[str] = "Arayış & Sohbet VIP"
    has_media: bool = False
    save_if_lead: bool = False


# --- API Routes ---
@app.get("/api/stats")
async def get_stats():
    return {**db.get_statistics(), "telegram_sender_connected": outreach.send_message_func is not None}


@app.get("/api/leads")
async def get_leads(
    status: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    min_score: int = Query(0),
    search: Optional[str] = Query(None),
    limit: int = Query(100),
    offset: int = Query(0),
):
    return db.get_leads(
        status=status,
        category=category,
        min_score=min_score,
        search=search,
        limit=limit,
        offset=offset,
    )


@app.get("/api/leads/{lead_id}")
async def get_lead(lead_id: int):
    lead = db.get_lead(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead bulunamadı")
    pitch = outreach.generate_pitch(lead)
    return {"lead": lead, "suggested_pitch": pitch}


@app.post("/api/leads/{lead_id}/status")
async def update_status(lead_id: int, req: StatusUpdateRequest):
    success = db.update_lead_status(lead_id, req.status, req.notes)
    if not success:
        raise HTTPException(status_code=404, detail="Lead güncellenemedi")
    return {"success": True, "lead_id": lead_id, "new_status": req.status}


@app.post("/api/leads/{lead_id}/send-dm")
async def send_dm(lead_id: int, req: SendDMRequest):
    result = await outreach.send_dm_to_lead(lead_id=lead_id, custom_message=req.custom_message)
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error", "DM gönderilemedi"))
    return result


@app.get("/api/templates")
async def get_templates():
    return db.get_templates()


@app.post("/api/templates/update")
async def update_template(req: TemplateUpdateRequest):
    success = db.update_template(req.template_id, req.body, req.subject)
    if not success:
        raise HTTPException(status_code=404, detail="Şablon güncellenemedi")
    return {"success": True}


@app.get("/api/settings")
async def get_settings():
    return db.get_settings()


@app.post("/api/settings/update")
async def update_setting(req: SettingUpdateRequest):
    db.update_setting(req.key, req.value)
    return {"success": True, "key": req.key, "value": req.value}


@app.get("/api/logs")
async def get_logs(limit: int = Query(50)):
    return db.get_outreach_logs(limit=limit)


@app.post("/api/simulate")
async def simulate_detection(req: SimulateMessageRequest):
    analysis = detector.analyze(
        text=req.text,
        sender_username=req.username,
        sender_first_name=req.first_name,
        has_media=req.has_media,
    )

    lead_record = None
    if req.save_if_lead and analysis.is_lead:
        lead_record = db.upsert_lead(
            telegram_user_id=None,
            username=req.username,
            first_name=req.first_name,
            group_id=None,
            group_title=req.group_title,
            detected_category=analysis.category,
            confidence_score=analysis.confidence_score,
            detected_message=req.text,
            notes=f"Simülasyon eşleşmesi: {', '.join(analysis.matched_keywords)}",
        )

    # Generate sample pitch
    sample_lead = {
        "detected_category": analysis.category,
        "first_name": req.first_name,
        "username": req.username,
    }
    suggested_pitch = outreach.generate_pitch(sample_lead)

    return {
        "analysis": {
            "is_lead": analysis.is_lead,
            "confidence_score": analysis.confidence_score,
            "category": analysis.category,
            "matched_keywords": analysis.matched_keywords,
            "reasons": analysis.reasons,
            "lead_type": analysis.lead_type,
        },
        "suggested_pitch": suggested_pitch,
        "saved_lead": lead_record,
    }


# --- UI Route (HTML Single Page App) ---
@app.get("/", response_class=HTMLResponse)
async def serve_dashboard():
    return HTML_CONTENT


HTML_CONTENT = """<!DOCTYPE html>
<html lang="tr">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>GavatCore | Şovcu Lead Tespit & DM Satış Paneli</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@300;400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
  <style>
    :root {
      --bg: #0b0f19;
      --card-bg: rgba(17, 24, 39, 0.85);
      --card-border: rgba(255, 255, 255, 0.08);
      --primary: #6366f1;
      --primary-hover: #4f46e5;
      --accent: #ec4899;
      --accent-glow: rgba(236, 72, 153, 0.25);
      --success: #10b981;
      --warning: #f59e0b;
      --danger: #ef4444;
      --text: #f3f4f6;
      --text-muted: #9ca3af;
      --radius: 14px;
      --transition: all 0.2s cubic-bezier(0.4, 0, 0.2, 1);
    }

    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: 'Plus Jakarta Sans', sans-serif;
      background-color: var(--bg);
      background-image: 
        radial-gradient(at 0% 0%, rgba(99, 102, 241, 0.15) 0px, transparent 50%),
        radial-gradient(at 100% 100%, rgba(236, 72, 153, 0.12) 0px, transparent 50%);
      color: var(--text);
      min-height: 100vh;
      display: flex;
      flex-direction: column;
    }

    /* Header */
    header {
      padding: 18px 32px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      background: rgba(11, 15, 25, 0.7);
      backdrop-filter: blur(16px);
      border-bottom: 1px solid var(--card-border);
      position: sticky;
      top: 0;
      z-index: 100;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 14px;
    }
    .brand-icon {
      font-size: 28px;
      background: linear-gradient(135deg, #ec4899, #8b5cf6);
      width: 46px;
      height: 46px;
      display: flex;
      align-items: center;
      justify-content: center;
      border-radius: 12px;
      box-shadow: 0 4px 20px var(--accent-glow);
    }
    .brand-info h1 {
      font-size: 19px;
      font-weight: 800;
      letter-spacing: -0.5px;
      background: linear-gradient(90deg, #fff, #cbd5e1);
      -webkit-background-clip: text;
      -webkit-text-fill-color: transparent;
    }
    .brand-info span {
      font-size: 12px;
      color: var(--text-muted);
      font-weight: 500;
    }

    .nav-actions {
      display: flex;
      align-items: center;
      gap: 12px;
    }
    .badge-status {
      display: flex;
      align-items: center;
      gap: 8px;
      background: rgba(16, 185, 129, 0.1);
      color: var(--success);
      padding: 6px 14px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: 600;
      border: 1px solid rgba(16, 185, 129, 0.25);
    }
    .pulse-dot {
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: var(--success);
      box-shadow: 0 0 10px var(--success);
      animation: pulse 2s infinite;
    }
    @keyframes pulse { 0% { opacity: 0.4; } 50% { opacity: 1; } 100% { opacity: 0.4; } }

    /* Layout */
    .container {
      max-width: 1400px;
      margin: 0 auto;
      padding: 24px 32px;
      width: 100%;
      flex: 1;
    }

    /* KPI Grid */
    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
      gap: 16px;
      margin-bottom: 24px;
    }
    .kpi-card {
      background: var(--card-bg);
      border: 1px solid var(--card-border);
      border-radius: var(--radius);
      padding: 20px;
      backdrop-filter: blur(12px);
      transition: var(--transition);
      position: relative;
      overflow: hidden;
    }
    .kpi-card:hover {
      transform: translateY(-2px);
      border-color: rgba(255, 255, 255, 0.15);
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.3);
    }
    .kpi-card::before {
      content: '';
      position: absolute;
      top: 0; left: 0; right: 0; height: 3px;
      background: linear-gradient(90deg, var(--primary), var(--accent));
      opacity: 0.7;
    }
    .kpi-title {
      font-size: 13px;
      color: var(--text-muted);
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.5px;
      margin-bottom: 8px;
    }
    .kpi-value {
      font-size: 32px;
      font-weight: 800;
      letter-spacing: -1px;
      color: #fff;
    }
    .kpi-sub {
      font-size: 12px;
      color: var(--text-muted);
      margin-top: 4px;
      display: flex;
      justify-content: space-between;
    }

    /* Main Tabs */
    .tabs-header {
      display: flex;
      gap: 10px;
      border-bottom: 1px solid var(--card-border);
      margin-bottom: 20px;
    }
    .tab-btn {
      background: none;
      border: none;
      color: var(--text-muted);
      font-family: inherit;
      font-size: 14px;
      font-weight: 600;
      padding: 12px 18px;
      cursor: pointer;
      position: relative;
      transition: var(--transition);
    }
    .tab-btn.active {
      color: #fff;
    }
    .tab-btn.active::after {
      content: '';
      position: absolute;
      bottom: -1px; left: 0; right: 0;
      height: 2px;
      background: var(--accent);
      border-radius: 2px;
    }

    /* Panel Content */
    .tab-content { display: none; }
    .tab-content.active { display: block; }

    /* Filters Bar */
    .filters-bar {
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      margin-bottom: 20px;
      background: var(--card-bg);
      padding: 14px 18px;
      border-radius: var(--radius);
      border: 1px solid var(--card-border);
      align-items: center;
      justify-content: space-between;
    }
    .filter-group {
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
      align-items: center;
    }
    select, input[type="text"] {
      background: rgba(15, 23, 42, 0.7);
      border: 1px solid var(--card-border);
      color: #fff;
      font-family: inherit;
      font-size: 13px;
      padding: 8px 14px;
      border-radius: 8px;
      outline: none;
      transition: var(--transition);
    }
    select:focus, input[type="text"]:focus {
      border-color: var(--primary);
      box-shadow: 0 0 0 2px rgba(99, 102, 241, 0.2);
    }

    /* Buttons */
    .btn {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      background: var(--primary);
      color: #fff;
      border: none;
      padding: 8px 16px;
      border-radius: 8px;
      font-family: inherit;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      transition: var(--transition);
    }
    .btn:hover { background: var(--primary-hover); transform: translateY(-1px); }
    .btn-accent {
      background: linear-gradient(135deg, #ec4899, #db2777);
      box-shadow: 0 4px 14px var(--accent-glow);
    }
    .btn-accent:hover { filter: brightness(1.1); }
    .btn-sm { padding: 5px 10px; font-size: 12px; }
    .btn-outline {
      background: transparent;
      border: 1px solid var(--card-border);
      color: var(--text-muted);
    }
    .btn-outline:hover {
      background: rgba(255, 255, 255, 0.05);
      color: #fff;
      border-color: rgba(255, 255, 255, 0.2);
    }

    /* Table */
    .table-container {
      background: var(--card-bg);
      border: 1px solid var(--card-border);
      border-radius: var(--radius);
      overflow-x: auto;
      backdrop-filter: blur(12px);
    }
    table {
      width: 100%;
      border-collapse: collapse;
      text-align: left;
      font-size: 13px;
    }
    th {
      padding: 14px 18px;
      background: rgba(15, 23, 42, 0.6);
      color: var(--text-muted);
      font-weight: 600;
      border-bottom: 1px solid var(--card-border);
      text-transform: uppercase;
      font-size: 11px;
      letter-spacing: 0.5px;
    }
    td {
      padding: 14px 18px;
      border-bottom: 1px solid rgba(255, 255, 255, 0.04);
      vertical-align: middle;
    }
    tr:hover td {
      background: rgba(255, 255, 255, 0.02);
    }

    /* Badges */
    .pill {
      display: inline-block;
      padding: 4px 9px;
      border-radius: 6px;
      font-size: 11px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.3px;
    }
    .pill-cam { background: rgba(236, 72, 153, 0.15); color: #f472b6; border: 1px solid rgba(236, 72, 153, 0.3); }
    .pill-archive { background: rgba(139, 92, 246, 0.15); color: #c084fc; border: 1px solid rgba(139, 92, 246, 0.3); }
    .pill-vip { background: rgba(245, 158, 11, 0.15); color: #fbbf24; border: 1px solid rgba(245, 158, 11, 0.3); }
    .pill-custom { background: rgba(59, 130, 246, 0.15); color: #60a5fa; border: 1px solid rgba(59, 130, 246, 0.3); }
    .pill-general { background: rgba(148, 163, 184, 0.15); color: #cbd5e1; border: 1px solid rgba(148, 163, 184, 0.3); }

    .status-badge {
      padding: 4px 8px;
      border-radius: 6px;
      font-size: 11px;
      font-weight: 600;
    }
    .status-discovered { background: rgba(100, 116, 139, 0.2); color: #94a3b8; }
    .status-contacted { background: rgba(59, 130, 246, 0.2); color: #60a5fa; }
    .status-replied { background: rgba(245, 158, 11, 0.2); color: #fbbf24; }
    .status-interested { background: rgba(139, 92, 246, 0.2); color: #c084fc; font-weight: 700; }
    .status-converted { background: rgba(16, 185, 129, 0.2); color: #34d399; font-weight: 800; border: 1px solid rgba(16, 185, 129, 0.4); }
    .status-rejected { background: rgba(239, 68, 68, 0.15); color: #f87171; }
    .status-blacklisted { background: rgba(0, 0, 0, 0.4); color: #6b7280; text-decoration: line-through; }

    /* Score Bar */
    .score-container {
      display: flex;
      align-items: center;
      gap: 8px;
    }
    .score-bar {
      flex: 1;
      height: 6px;
      background: rgba(255, 255, 255, 0.1);
      border-radius: 3px;
      overflow: hidden;
      min-width: 50px;
    }
    .score-fill {
      height: 100%;
      border-radius: 3px;
    }
    .score-high { background: #10b981; }
    .score-med { background: #f59e0b; }
    .score-low { background: #ef4444; }

    /* Message snippet */
    .msg-snippet {
      max-width: 280px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      color: var(--text-muted);
      font-family: 'JetBrains Mono', monospace;
      font-size: 11px;
    }

    /* Modal */
    .modal-backdrop {
      display: none;
      position: fixed;
      inset: 0;
      background: rgba(0, 0, 0, 0.7);
      backdrop-filter: blur(8px);
      z-index: 200;
      align-items: center;
      justify-content: center;
      padding: 20px;
    }
    .modal-backdrop.active { display: flex; }
    .modal {
      background: #111827;
      border: 1px solid var(--card-border);
      border-radius: var(--radius);
      width: 100%;
      max-width: 600px;
      box-shadow: 0 20px 40px rgba(0, 0, 0, 0.6);
      overflow: hidden;
      animation: modalIn 0.2s ease-out;
    }
    @keyframes modalIn { from { opacity: 0; transform: scale(0.95); } to { opacity: 1; transform: scale(1); } }
    .modal-header {
      padding: 16px 22px;
      border-bottom: 1px solid var(--card-border);
      display: flex;
      justify-content: space-between;
      align-items: center;
    }
    .modal-header h3 { font-size: 16px; font-weight: 700; }
    .modal-close {
      background: none;
      border: none;
      color: var(--text-muted);
      font-size: 20px;
      cursor: pointer;
    }
    .modal-body {
      padding: 20px 22px;
    }
    .modal-footer {
      padding: 14px 22px;
      border-top: 1px solid var(--card-border);
      display: flex;
      justify-content: flex-end;
      gap: 10px;
      background: rgba(15, 23, 42, 0.4);
    }
    textarea {
      width: 100%;
      height: 140px;
      background: rgba(15, 23, 42, 0.8);
      border: 1px solid var(--card-border);
      border-radius: 8px;
      color: #fff;
      font-family: inherit;
      font-size: 13px;
      padding: 12px;
      resize: vertical;
      outline: none;
    }
    textarea:focus { border-color: var(--primary); }

    /* Sandbox Simulator */
    .sandbox-grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 20px;
    }
    .sandbox-card {
      background: var(--card-bg);
      border: 1px solid var(--card-border);
      border-radius: var(--radius);
      padding: 22px;
    }
    .sandbox-card h3 {
      font-size: 16px;
      margin-bottom: 14px;
      display: flex;
      align-items: center;
      gap: 8px;
    }
    .form-group {
      margin-bottom: 14px;
    }
    .form-group label {
      display: block;
      font-size: 12px;
      color: var(--text-muted);
      margin-bottom: 6px;
      font-weight: 600;
    }

    /* Toast */
    #toast {
      position: fixed;
      bottom: 24px;
      right: 24px;
      background: #1f2937;
      color: #fff;
      border: 1px solid var(--card-border);
      padding: 12px 20px;
      border-radius: 8px;
      box-shadow: 0 10px 25px rgba(0,0,0,0.5);
      z-index: 999;
      display: none;
      font-size: 13px;
      font-weight: 500;
    }
    #toast.show { display: block; animation: toastIn 0.2s ease-out; }
    @keyframes toastIn { from { transform: translateY(10px); opacity: 0; } to { transform: translateY(0); opacity: 1; } }

    @media (max-width: 900px) {
      .sandbox-grid { grid-template-columns: 1fr; }
      header { padding: 14px 18px; }
      .container { padding: 16px; }
    }
  </style>
</head>
<body>

  <!-- Header -->
  <header>
    <div class="brand">
      <div class="brand-icon">💃</div>
      <div class="brand-info">
        <h1>GavatCore Creator & Şovcu Lead Agent</h1>
        <span>Telegram Gruplarından Akıllı Model Tespiti & DM Satış Otomasyonu</span>
      </div>
    </div>
    <div class="nav-actions">
      <div class="badge-status">
        <span class="pulse-dot" id="agent-status-dot"></span>
        <span id="agent-status">Durum kontrol ediliyor</span>
      </div>
      <button class="btn btn-outline btn-sm" onclick="fetchData()">🔄 Yenile</button>
    </div>
  </header>

  <div class="container">
    <!-- KPI Section -->
    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-title">Tespit Edilen Şovcular</div>
        <div class="kpi-value" id="kpi-total">0</div>
        <div class="kpi-sub"><span>Grup havuzundan</span> <span id="kpi-discovered-sub">0 yeni</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-title">DM Gönderilen (Outreach)</div>
        <div class="kpi-value" id="kpi-contacted" style="color: #60a5fa;">0</div>
        <div class="kpi-sub"><span>Bugün gönderilen:</span> <span id="kpi-today">0</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-title">Yanıt & İlgi Oranı</div>
        <div class="kpi-value" id="kpi-reply-rate" style="color: #c084fc;">%0</div>
        <div class="kpi-sub"><span>İlgilenen:</span> <span id="kpi-interested">0 model</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-title">Başarılı Satış (Bot Alan)</div>
        <div class="kpi-value" id="kpi-converted" style="color: #34d399;">0</div>
        <div class="kpi-sub"><span>Dönüşüm:</span> <span id="kpi-conv-rate">%0</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-title">Kalan Günlük Kota</div>
        <div class="kpi-value" id="kpi-quota" style="color: #fbbf24;">25</div>
        <div class="kpi-sub"><span>Maksimum limit:</span> <span id="kpi-limit">25 DM</span></div>
      </div>
    </div>

    <!-- Navigation Tabs -->
    <div class="tabs-header">
      <button class="tab-btn active" onclick="switchTab('leads')">📋 Şovcu Lead Havuzu</button>
      <button class="tab-btn" onclick="switchTab('sandbox')">🧪 Canlı Tespit Simülatörü</button>
      <button class="tab-btn" onclick="switchTab('templates')">✍️ DM Satış Şablonları</button>
      <button class="tab-btn" onclick="switchTab('logs')">📜 Gönderim Geçmişi</button>
      <button class="tab-btn" onclick="switchTab('settings')">⚙️ Ajan Ayarları</button>
    </div>

    <!-- TAB 1: LEADS -->
    <div id="tab-leads" class="tab-content active">
      <div class="filters-bar">
        <div class="filter-group">
          <input type="text" id="search-input" placeholder="🔍 İsim, @kullanıcı veya mesaj ara..." onkeyup="filterLeads()">
          <select id="status-filter" onchange="filterLeads()">
            <option value="all">Tüm Durumlar</option>
            <option value="discovered">Keşfedildi (Yeni)</option>
            <option value="contacted">DM Gönderildi</option>
            <option value="replied">Cevap Yazdı</option>
            <option value="interested">İlgileniyor 🔥</option>
            <option value="converted">Satın Aldı 💎</option>
            <option value="rejected">Reddetti</option>
            <option value="blacklisted">Kara Liste</option>
          </select>
          <select id="category-filter" onchange="filterLeads()">
            <option value="all">Tüm Kategoriler</option>
            <option value="CAM_SHOW">Görüntülü Şov</option>
            <option value="ARCHIVE_MEDIA">Arşiv & Video Satışı</option>
            <option value="VIP_GROUP">VIP Grup / Abonelik</option>
            <option value="CUSTOM_REQUEST">Özel İstek / Chat</option>
            <option value="GENERAL">Genel Model</option>
          </select>
          <select id="score-filter" onchange="filterLeads()">
            <option value="0">Min Güven: %0</option>
            <option value="50">Min Güven: %50</option>
            <option value="70">Min Güven: %70 (Yüksek Öncelik)</option>
          </select>
        </div>
        <div class="filter-group">
          <button class="btn btn-accent btn-sm" onclick="openSimulateModal()">➕ Manuel Lead Test Et</button>
        </div>
      </div>

      <div class="table-container">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>Kullanıcı / İsim</th>
              <th>Kategori</th>
              <th>Güven Skoru</th>
              <th>Kaynak Grup</th>
              <th>Tespit Edilen İlan / Mesaj</th>
              <th>Durum</th>
              <th>Son İşlem</th>
              <th>Aksiyonlar</th>
            </tr>
          </thead>
          <tbody id="leads-tbody">
            <tr><td colspan="9" style="text-align:center; padding: 30px; color: var(--text-muted);">Yükleniyor...</td></tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- TAB 2: SANDBOX SIMULATOR -->
    <div id="tab-sandbox" class="tab-content">
      <div class="sandbox-grid">
        <div class="sandbox-card">
          <h3>📥 Grup Mesajı Test Et</h3>
          <div class="form-group">
            <label>Grupta Atılan Mesaj Metni:</label>
            <textarea id="sim-text" placeholder="Örnek: Kızlar ve beyler görüntülü şov seanslarım başladı, papara/iban var 200₺ dm gelin arşiv de satılık..."></textarea>
          </div>
          <div class="form-group">
            <label>Gönderen Kullanıcı Adı (@username):</label>
            <input type="text" id="sim-username" style="width:100%" placeholder="@geisha_showx">
          </div>
          <div class="form-group">
            <label>Gönderen İsmi:</label>
            <input type="text" id="sim-firstname" style="width:100%" placeholder="Selin (Cam Show 🌸)">
          </div>
          <div class="form-group">
            <label>
              <input type="checkbox" id="sim-media"> Fotoğraf/Video Medyası Var mı? (+10 puan)
            </label>
          </div>
          <div class="form-group">
            <label>
              <input type="checkbox" id="sim-save"> Eşleşirse Doğrudan Lead Olarak Kaydet
            </label>
          </div>
          <button class="btn btn-accent" style="width:100%" onclick="runSimulation()">🚀 Ajanı Çalıştır & Analiz Et</button>
        </div>

        <div class="sandbox-card">
          <h3>📊 NLP Analiz & Satış Önerisi</h3>
          <div id="sim-result" style="color: var(--text-muted); font-size: 13px;">
            Henüz analiz yapılmadı. Sol taraftan örnek bir grup mesajı girin.
          </div>
        </div>
      </div>
    </div>

    <!-- TAB 3: TEMPLATES -->
    <div id="tab-templates" class="tab-content">
      <div id="templates-container" style="display: grid; gap: 18px;">
        <!-- Loaded via JS -->
      </div>
    </div>

    <!-- TAB 4: LOGS -->
    <div id="tab-logs" class="tab-content">
      <div class="table-container">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>Lead Kullanıcı</th>
              <th>Kategori</th>
              <th>Kanal</th>
              <th>Gönderilen DM Metni</th>
              <th>Durum</th>
              <th>Tarih</th>
            </tr>
          </thead>
          <tbody id="logs-tbody"></tbody>
        </table>
      </div>
    </div>

    <!-- TAB 5: SETTINGS -->
    <div id="tab-settings" class="tab-content">
      <div class="sandbox-card" style="max-width: 650px;">
        <h3>⚙️ Ajan & Güvenlik Ayarları</h3>
        <div class="form-group">
          <label>Otomatik DM Gönderimi:</label>
          <select id="setting-auto-dm" style="width:100%">
            <option value="true">Aktif (Otomatik DM At)</option>
            <option value="false">Pasif (Yalnızca Operatör Onaylı)</option>
          </select>
        </div>
        <div class="form-group">
          <label>Günlük Maksimum DM Limiti (Anti-Ban):</label>
          <input type="text" id="setting-daily-limit" style="width:100%">
        </div>
        <div class="form-group">
          <label>İki DM Arası Bekleme Süresi (Saniye):</label>
          <input type="text" id="setting-cooldown" style="width:100%">
        </div>
        <div class="form-group">
          <label>Minimum Güven Skoru Eşiği (%):</label>
          <input type="text" id="setting-min-score" style="width:100%">
        </div>
        <div class="form-group">
          <label>Satış Botu / Tanıtım Linki:</label>
          <input type="text" id="setting-bot-link" style="width:100%">
        </div>
        <button class="btn btn-accent" onclick="saveSettings()">💾 Ayarları Kaydet</button>
      </div>
    </div>

  </div>

  <!-- DM Sender Modal -->
  <div id="dm-modal" class="modal-backdrop">
    <div class="modal">
      <div class="modal-header">
        <h3 id="modal-title">✉️ DM Satış Mesajı Gönder</h3>
        <button class="modal-close" onclick="closeModal('dm-modal')">×</button>
      </div>
      <div class="modal-body">
        <input type="hidden" id="modal-lead-id">
        <div style="font-size: 12px; color: var(--text-muted); margin-bottom: 12px;" id="modal-lead-info"></div>
        <div class="form-group">
          <label>Mesaj İçeriği (Özelleştirebilirsiniz):</label>
          <textarea id="modal-message-text"></textarea>
        </div>
      </div>
      <div class="modal-footer">
        <button class="btn btn-outline" onclick="closeModal('dm-modal')">İptal</button>
        <button class="btn btn-accent" onclick="confirmSendDM()">🚀 DM Gönder</button>
      </div>
    </div>
  </div>

  <!-- Status Changer Modal -->
  <div id="status-modal" class="modal-backdrop">
    <div class="modal">
      <div class="modal-header">
        <h3>🔄 Durum Güncelle</h3>
        <button class="modal-close" onclick="closeModal('status-modal')">×</button>
      </div>
      <div class="modal-body">
        <input type="hidden" id="status-lead-id">
        <div class="form-group">
          <label>Yeni Durum:</label>
          <select id="modal-status-select" style="width: 100%;">
            <option value="discovered">Keşfedildi</option>
            <option value="contacted">DM Gönderildi</option>
            <option value="replied">Cevap Yazdı</option>
            <option value="interested">İlgileniyor 🔥</option>
            <option value="converted">Satın Aldı 💎</option>
            <option value="rejected">Reddetti</option>
            <option value="blacklisted">Kara Liste ⛔</option>
          </select>
        </div>
        <div class="form-group">
          <label>Not / Açıklama:</label>
          <input type="text" id="modal-status-notes" style="width:100%" placeholder="Örn: Bot demosunu beğendi, akşam lisans alacak">
        </div>
      </div>
      <div class="modal-footer">
        <button class="btn btn-outline" onclick="closeModal('status-modal')">İptal</button>
        <button class="btn btn-accent" onclick="confirmUpdateStatus()">Kaydet</button>
      </div>
    </div>
  </div>

  <div id="toast"></div>

  <script>
    let currentLeads = [];

    async function fetchData() {
      await Promise.all([loadStats(), loadLeads(), loadTemplates(), loadLogs(), loadSettings()]);
    }

    async function loadStats() {
      try {
        const res = await fetch('api/stats');
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const d = await res.json();
        document.getElementById('agent-status').textContent = d.telegram_sender_connected
          ? 'Telegram göndericisi bağlı' : 'Panel açık • Telegram göndericisi bağlı değil';
        document.getElementById('agent-status-dot').style.background = d.telegram_sender_connected ? '#10b981' : '#f59e0b';
        document.getElementById('kpi-total').textContent = d.total_leads;
        document.getElementById('kpi-discovered-sub').textContent = `${d.discovered} yeni`;
        document.getElementById('kpi-contacted').textContent = d.contacted;
        document.getElementById('kpi-today').textContent = `${d.today_contacted} DM`;
        document.getElementById('kpi-reply-rate').textContent = `%${d.reply_rate_pct}`;
        document.getElementById('kpi-interested').textContent = `${d.interested} model`;
        document.getElementById('kpi-converted').textContent = d.converted;
        document.getElementById('kpi-conv-rate').textContent = `%${d.conversion_rate_pct}`;
        document.getElementById('kpi-quota').textContent = d.remaining_quota;
        document.getElementById('kpi-limit').textContent = `${d.daily_limit} DM`;
      } catch (e) {
        console.error('Stats error:', e);
      }
    }

    async function loadLeads() {
      try {
        const status = document.getElementById('status-filter').value;
        const category = document.getElementById('category-filter').value;
        const score = document.getElementById('score-filter').value;
        const search = document.getElementById('search-input').value;

        const params = new URLSearchParams({
          status: status,
          category: category,
          min_score: score,
          search: search,
          limit: 100
        });

        const res = await fetch(`api/leads?${params}`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        currentLeads = await res.json();
        renderLeads(currentLeads);
      } catch (e) {
        console.error('Leads error:', e);
      }
    }

    function renderLeads(leads) {
      const tbody = document.getElementById('leads-tbody');
      if (!leads.length) {
        tbody.innerHTML = '<tr><td colspan="9" style="text-align:center; padding: 30px; color: var(--text-muted);">Kriterlere uygun şovcu lead bulunamadı.</td></tr>';
        return;
      }

      tbody.innerHTML = leads.map(l => {
        const catBadge = getCategoryBadge(l.detected_category);
        const statusBadge = getStatusBadge(l.status);
        const scoreClass = l.confidence_score >= 70 ? 'score-high' : l.confidence_score >= 50 ? 'score-med' : 'score-low';
        const displayUser = l.username ? `@${l.username}` : (l.first_name || `User #${l.telegram_user_id || l.id}`);

        return `
          <tr>
            <td><strong style="color:var(--text-muted)">#${l.id}</strong></td>
            <td>
              <div style="font-weight: 700;">${escapeHtml(displayUser)}</div>
              <div style="font-size: 11px; color: var(--text-muted);">${escapeHtml(l.first_name || '')}</div>
            </td>
            <td>${catBadge}</td>
            <td>
              <div class="score-container">
                <span style="font-weight:700; font-size:12px;">%${l.confidence_score}</span>
                <div class="score-bar">
                  <div class="score-fill ${scoreClass}" style="width: ${l.confidence_score}%"></div>
                </div>
              </div>
            </td>
            <td><span style="color:var(--text-muted); font-size:12px;">${escapeHtml(l.group_title || 'Bilinmiyor')}</span></td>
            <td><div class="msg-snippet" title="${escapeHtml(l.detected_message || '')}">${escapeHtml(l.detected_message || '')}</div></td>
            <td>${statusBadge}</td>
            <td><span style="color:var(--text-muted); font-size:11px;">${formatDate(l.last_contact_at || l.created_at)}</span></td>
            <td>
              <div style="display: flex; gap: 6px;">
                <button class="btn btn-accent btn-sm" onclick="openSendDMModal(${l.id})">💬 DM</button>
                <button class="btn btn-outline btn-sm" onclick="openStatusModal(${l.id}, '${l.status}')">🔄</button>
              </div>
            </td>
          </tr>
        `;
      }).join('');
    }

    function getCategoryBadge(cat) {
      switch(cat) {
        case 'CAM_SHOW': return '<span class="pill pill-cam">🎥 Görüntülü Şov</span>';
        case 'ARCHIVE_MEDIA': return '<span class="pill pill-archive">📦 Arşiv Satışı</span>';
        case 'VIP_GROUP': return '<span class="pill pill-vip">👑 VIP Grup</span>';
        case 'CUSTOM_REQUEST': return '<span class="pill pill-custom">✨ Özel İstek</span>';
        default: return '<span class="pill pill-general">💫 Genel Model</span>';
      }
    }

    function getStatusBadge(st) {
      const labels = {
        'discovered': 'Keşfedildi',
        'contacted': 'DM Gönderildi',
        'replied': 'Yanıtladı',
        'interested': 'İlgileniyor 🔥',
        'converted': 'Satın Aldı 💎',
        'rejected': 'Reddetti',
        'blacklisted': 'Kara Liste ⛔'
      };
      return `<span class="status-badge status-${escapeHtml(st)}">${escapeHtml(labels[st] || st)}</span>`;
    }

    async function openSendDMModal(leadId) {
      try {
        const res = await fetch(`api/leads/${leadId}`);
        const data = await res.json();
        const lead = data.lead;
        document.getElementById('modal-lead-id').value = lead.id;
        document.getElementById('modal-lead-info').textContent = 
          `Alıcı: ${lead.username ? '@' + lead.username : lead.first_name} | Kategori: ${lead.detected_category} | Skor: %${lead.confidence_score}`;
        document.getElementById('modal-message-text').value = data.suggested_pitch;
        document.getElementById('dm-modal').classList.add('active');
      } catch (e) {
        showToast('Lead detayları alınamadı');
      }
    }

    async function confirmSendDM() {
      const leadId = document.getElementById('modal-lead-id').value;
      const customMessage = document.getElementById('modal-message-text').value;

      try {
        const res = await fetch(`api/leads/${leadId}/send-dm`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ lead_id: parseInt(leadId), custom_message: customMessage })
        });
        const d = await res.json();
        if (res.ok && d.success) {
          showToast('✅ DM başarıyla iletildi!');
          closeModal('dm-modal');
          fetchData();
        } else {
          showToast(`❌ Hata: ${d.detail || 'Gönderilemedi'}`);
        }
      } catch (e) {
        showToast('İletişim hatası oluştu');
      }
    }

    function openStatusModal(leadId, currentStatus) {
      document.getElementById('status-lead-id').value = leadId;
      document.getElementById('modal-status-select').value = currentStatus;
      document.getElementById('status-modal').classList.add('active');
    }

    async function confirmUpdateStatus() {
      const leadId = document.getElementById('status-lead-id').value;
      const newStatus = document.getElementById('modal-status-select').value;
      const notes = document.getElementById('modal-status-notes').value;

      try {
        const res = await fetch(`api/leads/${leadId}/status`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ status: newStatus, notes: notes || null })
        });
        if (res.ok) {
          showToast('✅ Durum güncellendi');
          closeModal('status-modal');
          fetchData();
        } else {
          showToast('Güncelleme başarısız');
        }
      } catch (e) {
        showToast('Bağlantı hatası');
      }
    }

    async function runSimulation() {
      const text = document.getElementById('sim-text').value.trim();
      const username = document.getElementById('sim-username').value.trim();
      const firstname = document.getElementById('sim-firstname').value.trim();
      const hasMedia = document.getElementById('sim-media').checked;
      const saveLead = document.getElementById('sim-save').checked;

      if (!text) {
        showToast('Lütfen test edilecek mesaj metnini girin');
        return;
      }

      try {
        const res = await fetch('api/simulate', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            text: text,
            username: username || null,
            first_name: firstname || null,
            has_media: hasMedia,
            save_if_lead: saveLead
          })
        });
        const d = await res.json();
        const a = d.analysis;

        const resultHtml = `
          <div style="background: rgba(15,23,42,0.6); padding: 16px; border-radius: 8px; border: 1px solid var(--card-border); margin-bottom: 14px;">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom: 10px;">
              <span style="font-weight:700; font-size:15px; color:${a.is_lead ? '#10b981' : '#ef4444'};">
                ${a.is_lead ? '🎯 ŞOVCU / MODEL SATICISI TESPİT EDİLDİ' : '❌ ŞOVCU DEĞİL (Müşteri veya Spam)'}
              </span>
              <span style="font-weight:800; font-size:16px;">%${a.confidence_score} Güven</span>
            </div>
            <div style="margin-bottom: 8px;"><strong>Kategori:</strong> ${getCategoryBadge(a.category)}</div>
            <div style="margin-bottom: 8px;"><strong>Eşleşen Kelimeler:</strong> <span style="color:#c084fc;">${escapeHtml(a.matched_keywords.join(', ') || 'Yok')}</span></div>
            <div style="font-size:12px; color:var(--text-muted);">
              <strong>Analiz Gerekçeleri:</strong>
              <ul style="margin-left: 18px; margin-top: 4px;">
                ${a.reasons.map(r => `<li>${escapeHtml(r)}</li>`).join('')}
              </ul>
            </div>
          </div>

          <div style="background: rgba(15,23,42,0.6); padding: 16px; border-radius: 8px; border: 1px solid var(--card-border);">
            <div style="font-weight:700; margin-bottom: 8px; color: #f472b6;">💡 Önerilen Otomatik DM Mesajı:</div>
            <div style="font-size: 13px; line-height: 1.5; white-space: pre-wrap; background: rgba(0,0,0,0.3); padding: 12px; border-radius: 6px;">${escapeHtml(d.suggested_pitch)}</div>
            ${d.saved_lead ? `<div style="margin-top: 10px; color:#10b981; font-weight:600;">✅ Lead #${d.saved_lead.id} olarak veritabanına kaydedildi!</div>` : ''}
          </div>
        `;

        document.getElementById('sim-result').innerHTML = resultHtml;
        if (saveLead) fetchData();
      } catch (e) {
        showToast('Simülasyon sırasında hata oluştu');
      }
    }

    async function loadTemplates() {
      try {
        const res = await fetch('api/templates');
        const list = await res.json();
        const container = document.getElementById('templates-container');
        container.innerHTML = list.map(t => `
          <div class="sandbox-card">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom: 12px;">
              <div>
                <h4 style="font-size: 15px; font-weight: 700;">${escapeHtml(t.name)}</h4>
                <span style="font-size: 12px; color: var(--text-muted);">${getCategoryBadge(t.category)}</span>
              </div>
              <button class="btn btn-sm btn-accent" onclick="saveTemplate('${t.id}')">💾 Kaydet</button>
            </div>
            <textarea id="tpl-${t.id}" style="height: 120px;">${escapeHtml(t.body)}</textarea>
          </div>
        `).join('');
      } catch (e) {
        console.error('Templates error:', e);
      }
    }

    async function saveTemplate(tplId) {
      const body = document.getElementById(`tpl-${tplId}`).value;
      try {
        const res = await fetch('api/templates/update', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ template_id: tplId, body: body })
        });
        if (res.ok) showToast('✅ Şablon güncellendi');
        else showToast('Kayıt başarısız');
      } catch (e) {
        showToast('Bağlantı hatası');
      }
    }

    async function loadLogs() {
      try {
        const res = await fetch('api/logs');
        const logs = await res.json();
        const tbody = document.getElementById('logs-tbody');
        if (!logs.length) {
          tbody.innerHTML = '<tr><td colspan="7" style="text-align:center; padding: 20px; color:var(--text-muted);">Henüz DM gönderimi yok.</td></tr>';
          return;
        }
        tbody.innerHTML = logs.map(l => `
          <tr>
            <td>#${l.id}</td>
            <td><strong>${escapeHtml(l.username ? '@' + l.username : (l.first_name || 'Lead #' + l.lead_id))}</strong></td>
            <td>${getCategoryBadge(l.detected_category || 'GENERAL')}</td>
            <td><code>${l.channel}</code></td>
            <td><div class="msg-snippet" title="${escapeHtml(l.message_text)}">${escapeHtml(l.message_text)}</div></td>
            <td><span class="status-badge status-${l.status === 'sent' ? 'contacted' : 'rejected'}">${l.status}</span></td>
            <td><span style="color:var(--text-muted); font-size:11px;">${formatDate(l.created_at)}</span></td>
          </tr>
        `).join('');
      } catch (e) {
        console.error('Logs error:', e);
      }
    }

    async function loadSettings() {
      try {
        const res = await fetch('api/settings');
        const s = await res.json();
        document.getElementById('setting-auto-dm').value = s.auto_dm_enabled || 'false';
        document.getElementById('setting-daily-limit').value = s.daily_dm_limit || '25';
        document.getElementById('setting-cooldown').value = s.cooldown_seconds || '180';
        document.getElementById('setting-min-score').value = s.min_confidence_score || '60';
        document.getElementById('setting-bot-link').value = s.sales_bot_link || 'https://t.me/gawatbababot/';
      } catch (e) {
        console.error('Settings error:', e);
      }
    }

    async function saveSettings() {
      const payload = [
        { key: 'auto_dm_enabled', value: document.getElementById('setting-auto-dm').value },
        { key: 'daily_dm_limit', value: document.getElementById('setting-daily-limit').value },
        { key: 'cooldown_seconds', value: document.getElementById('setting-cooldown').value },
        { key: 'min_confidence_score', value: document.getElementById('setting-min-score').value },
        { key: 'sales_bot_link', value: document.getElementById('setting-bot-link').value }
      ];

      for (const item of payload) {
        await fetch('api/settings/update', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(item)
        });
      }
      showToast('✅ Ayarlar kaydedildi');
      fetchData();
    }

    function switchTab(tabId) {
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      document.querySelectorAll('.tab-content').forEach(c => c.classList.remove('active'));
      event.target.classList.add('active');
      document.getElementById(`tab-${tabId}`).classList.add('active');
    }

    function filterLeads() {
      loadLeads();
    }

    function openSimulateModal() {
      switchTab('sandbox');
      document.querySelectorAll('.tab-btn')[1].classList.add('active');
      document.querySelectorAll('.tab-btn')[0].classList.remove('active');
    }

    function closeModal(id) {
      document.getElementById(id).classList.remove('active');
    }

    function showToast(msg) {
      const t = document.getElementById('toast');
      t.textContent = msg;
      t.classList.add('show');
      setTimeout(() => t.classList.remove('show'), 3000);
    }

    function escapeHtml(text) {
      return (text || '').replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
    }

    function formatDate(dStr) {
      if (!dStr) return '-';
      const d = new Date(dStr);
      return d.toLocaleTimeString('tr-TR', { hour: '2-digit', minute: '2-digit' }) + ' ' + d.toLocaleDateString('tr-TR', { day: '2-digit', month: '2-digit' });
    }

    // Initial load
    fetchData();
  </script>
</body>
</html>
"""

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("services.lead_agent.web_panel:app", host="0.0.0.0", port=8088, reload=True)
