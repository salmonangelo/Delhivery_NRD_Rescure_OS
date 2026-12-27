"use client";

import Link from "next/link";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import {
  ArrowSquareOut,
  BellRinging,
  CheckCircle,
  CloudArrowDown,
  Lock,
  LockOpen,
  MagnifyingGlass,
  PaperPlaneRight,
  PhoneOutgoing,
  ShieldWarning,
  SlidersHorizontal,
  Sparkle,
  Stack,
  UserCheck,
} from "@phosphor-icons/react";
import { api, getOpsWebSocketUrl } from "@/lib/api";
import type { AuditEvent, Conversation, OpsKPIs } from "@/lib/types";
import { BrandConfigModal } from "@/components/BrandConfigModal";

const STATUS_STYLES: Record<string, string> = {
  resolved: "bg-emerald-50 text-emerald-700 border-emerald-200",
  awaiting_confirmation: "bg-amber-50 text-amber-700 border-amber-200",
  collecting_address: "bg-sky-50 text-sky-700 border-sky-200",
  collecting_details: "bg-sky-50 text-sky-700 border-sky-200",
  opted_out: "bg-rose-50 text-rose-700 border-rose-200",
  closed_politely: "bg-slate-100 text-slate-700 border-slate-200",
  escalated_ops: "bg-orange-50 text-orange-700 border-orange-200",
  human_takeover: "bg-indigo-50 text-indigo-700 border-indigo-200",
  open: "bg-white text-slate-700 border-slate-200",
};

const LANG_LABEL: Record<string, string> = {
  en: "EN",
  hinglish: "Hinglish",
  hi: "हिन्दी",
  ta: "தமிழ்",
};

const EVENT_COLOR: Record<string, string> = {
  tms_write_verified: "bg-emerald-500",
  tms_write_attempted: "bg-amber-500",
  tms_write_failed: "bg-rose-500",
  pii_masked: "bg-sky-500",
  opt_out: "bg-rose-600",
  safety_blocked: "bg-rose-500",
  human_takeover: "bg-indigo-600",
  human_message_sent: "bg-indigo-500",
  reminder_sent: "bg-amber-500",
  voice_fallback_triggered: "bg-orange-500",
  escalated_ops: "bg-orange-600",
  ndr_ingested: "bg-teal-600",
};

function OpsConsoleInner() {
  const searchParams = useSearchParams();
  const [kpis, setKpis] = useState<OpsKPIs | null>(null);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedConv, setSelectedConv] = useState<Conversation | null>(null);
  const [timeline, setTimeline] = useState<AuditEvent[]>([]);
  const [wsConnected, setWsConnected] = useState(false);
  const [brandModalOpen, setBrandModalOpen] = useState(false);

  // Filters
  const [q, setQ] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [reasonFilter, setReasonFilter] = useState("");
  const [langFilter, setLangFilter] = useState("");
  const [brandFilter, setBrandFilter] = useState("");

  // Actions
  const [humanReply, setHumanReply] = useState("");
  const [busyMsg, setBusyMsg] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const seededRef = useRef(false);
  const autoInitRef = useRef(false);

  const showToast = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 4000);
  };

  const refreshListAndKpis = useCallback(async () => {
    try {
      const [kpiRes, listRes] = await Promise.all([
        api.getKpis(),
        api.listConversations({
          status: statusFilter || undefined,
          reason_code: reasonFilter || undefined,
          language: langFilter || undefined,
          brand: brandFilter || undefined,
          q: q || undefined,
        }),
      ]);
      setKpis(kpiRes);
      setConversations(listRes.data);
      setSelectedId((cur) => cur || (listRes.data[0]?.conversation_id ?? null));

      // Auto-populate when the queue is completely empty on first visit (prefer live TMS pool, fallback to demo preview)
      const noFilters = !statusFilter && !reasonFilter && !langFilter && !brandFilter && !q;
      if (!autoInitRef.current && noFilters && listRes.data.length === 0 && searchParams.get("seed") !== "1") {
        autoInitRef.current = true;
        try {
          const polled = await api.pollTms(1, 10);
          if (polled.started > 0) {
            showToast(`Auto-loaded ${polled.started} open NDRs from TMS`);
            const [nextKpi, nextList] = await Promise.all([api.getKpis(), api.listConversations()]);
            setKpis(nextKpi);
            setConversations(nextList.data);
            setSelectedId((cur) => cur || (nextList.data[0]?.conversation_id ?? null));
            return;
          }
        } catch {
          // TMS_API_KEY not configured yet; fall back cleanly to demo preview rows
        }
        try {
          const seeded = await api.seedDemo();
          if (seeded.created > 0) {
            showToast(`Loaded ${seeded.created} demo NDRs (set TMS_API_KEY for live pool)`);
            const [nextKpi, nextList] = await Promise.all([api.getKpis(), api.listConversations()]);
            setKpis(nextKpi);
            setConversations(nextList.data);
            setSelectedId((cur) => cur || (nextList.data[0]?.conversation_id ?? null));
          }
        } catch {
          // leave empty cleanly if backend is unreachable
        }
      }
    } catch {
      // handled cleanly via WS / toast on user action
    }
  }, [statusFilter, reasonFilter, langFilter, brandFilter, q, searchParams]);

  const refreshDetail = useCallback(async (cid: string | null) => {
    if (!cid) {
      setSelectedConv(null);
      setTimeline([]);
      return;
    }
    try {
      const d = await api.getConversationDetail(cid);
      setSelectedConv(d.conversation);
      setTimeline(d.timeline);
    } catch {
      setSelectedConv(null);
    }
  }, []);

  useEffect(() => {
    refreshListAndKpis();
  }, [refreshListAndKpis]);

  useEffect(() => {
    refreshDetail(selectedId);
  }, [selectedId, refreshDetail]);

  // Optional auto-seed from landing CTA (?seed=1)
  useEffect(() => {
    if (searchParams.get("seed") === "1" && !seededRef.current) {
      seededRef.current = true;
      api
        .seedDemo()
        .then((res) => {
          showToast(`Seeded ${res.created} multilingual demo NDRs`);
          refreshListAndKpis();
        })
        .catch((e) => showToast(`Seed failed: ${e.message}`));
    }
  }, [searchParams, refreshListAndKpis]);

  // Live WebSocket stream (/ws/ops)
  useEffect(() => {
    let active = true;
    let ws: WebSocket | null = null;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;

    const connect = () => {
      try {
        ws = new WebSocket(getOpsWebSocketUrl());
        ws.onopen = () => {
          if (active) setWsConnected(true);
        };
        ws.onclose = () => {
          if (!active) return;
          setWsConnected(false);
          retryTimer = setTimeout(connect, 2500);
        };
        ws.onerror = () => {
          ws?.close();
        };
        ws.onmessage = (evt) => {
          try {
            const payload = JSON.parse(evt.data);
            if (payload.kpis) setKpis(payload.kpis);
            if (payload.conversation) {
              refreshListAndKpis();
              if (payload.conversation.conversation_id === selectedId) {
                refreshDetail(selectedId);
              }
            }
          } catch {
            // ignore malformed frame
          }
        };
      } catch {
        setWsConnected(false);
      }
    };

    connect();
    return () => {
      active = false;
      if (retryTimer) clearTimeout(retryTimer);
      ws?.close();
    };
  }, [selectedId, refreshListAndKpis, refreshDetail]);

  const handleSeed = async () => {
    setBusyMsg("Seeding...");
    try {
      const res = await api.seedDemo();
      showToast(`Seeded ${res.created} demo conversations`);
      await refreshListAndKpis();
      if (res.conversations[0]) setSelectedId(res.conversations[0].conversation_id);
    } catch (e) {
      showToast(`Seed failed: ${e instanceof Error ? e.message : "error"}`);
    } finally {
      setBusyMsg(null);
    }
  };

  const handlePoll = async () => {
    setBusyMsg("Polling TMS...");
    try {
      const res = await api.pollTms(1, 5);
      showToast(`Polled ${res.polled} open NDRs, started ${res.started} chats`);
      await refreshListAndKpis();
    } catch (e) {
      showToast(`Poll error: ${e instanceof Error ? e.message : "configure TMS_API_KEY"}`);
    } finally {
      setBusyMsg(null);
    }
  };

  const handleTakeover = async () => {
    if (!selectedConv) return;
    const nextEnabled = !selectedConv.human_takeover;
    try {
      await api.setTakeover(selectedConv.conversation_id, nextEnabled, "Ops Lead", "Manual desk action");
      showToast(nextEnabled ? "Human Takeover enabled — AI paused" : "Returned conversation to AI agent");
      await Promise.all([refreshDetail(selectedConv.conversation_id), refreshListAndKpis()]);
    } catch (e) {
      showToast(`Takeover failed: ${e instanceof Error ? e.message : "error"}`);
    }
  };

  const handleSendHumanReply = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedConv || !humanReply.trim()) return;
    const text = humanReply.trim();
    setHumanReply("");
    try {
      await api.sendHumanReply(selectedConv.conversation_id, text, "Ops Lead");
      showToast("Reply sent from Ops desk");
      await Promise.all([refreshDetail(selectedConv.conversation_id), refreshListAndKpis()]);
    } catch (err) {
      showToast(`Reply failed: ${err instanceof Error ? err.message : "error"}`);
    }
  };

  const handleReminderTick = async () => {
    if (!selectedConv) return;
    try {
      const res = await api.tickReminder(selectedConv.conversation_id);
      showToast(`No-reply tick: ${res.result.action}${res.result.reason ? ` (${res.result.reason})` : ""}`);
      await Promise.all([refreshDetail(selectedConv.conversation_id), refreshListAndKpis()]);
    } catch (err) {
      showToast(`Tick failed: ${err instanceof Error ? err.message : "error"}`);
    }
  };

  const costOverTarget = (kpis?.cost_per_rescued_inr ?? 0) >= (kpis?.cost_target_inr ?? 10);

  return (
    <div className="min-h-[100dvh] flex flex-col bg-[#F5F7F6] text-[#11181C]">
      {/* Top Bar */}
      <header className="sticky top-0 z-30 bg-white border-b border-[#E1E6E4] px-5 py-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <Link href="/" className="flex items-center gap-2">
            <div className="h-8 w-8 rounded-lg bg-[#0F766E] text-white flex items-center justify-center">
              <Stack size={18} weight="bold" />
            </div>
            <div>
              <h1 className="text-sm font-semibold leading-none tracking-tight">Dellivery NDR Ops Console</h1>
              <p className="text-[11px] font-mono text-[#6E7B77] mt-0.5">Live Rescue Queue · Zero-LLM Safety</p>
            </div>
          </Link>
          <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border border-[#DDE3E0] text-[11px] font-mono">
            <span className={`h-1.5 w-1.5 rounded-full ${wsConnected ? "bg-emerald-500" : "bg-amber-400"}`} />
            {wsConnected ? "WS Live" : "Connecting"}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={handleSeed}
            disabled={!!busyMsg}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[#D4DCD9] bg-white text-xs font-medium hover:border-[#0F766E] disabled:opacity-50"
          >
            <Sparkle size={14} weight="bold" />
            {busyMsg === "Seeding..." ? "Seeding..." : "Seed 5 Demos"}
          </button>
          <button
            onClick={handlePoll}
            disabled={!!busyMsg}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[#D4DCD9] bg-white text-xs font-medium hover:border-[#0F766E] disabled:opacity-50"
          >
            <CloudArrowDown size={14} weight="bold" />
            {busyMsg === "Polling TMS..." ? "Polling..." : "Poll TMS (50/pg)"}
          </button>
          <button
            onClick={() => setBrandModalOpen(true)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#11181C] text-white text-xs font-medium hover:bg-[#273230]"
          >
            <SlidersHorizontal size={14} weight="bold" />
            Brand Config
          </button>
        </div>
      </header>

      {toast && (
        <div className="fixed bottom-5 right-5 z-50 px-4 py-2.5 rounded-xl bg-[#11181C] text-white text-xs font-medium shadow-lg">
          {toast}
        </div>
      )}

      {/* KPI Strip */}
      <section className="px-5 py-3.5 border-b border-[#E1E6E4] bg-white/80 grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
        <KpiCard label="Contacted" value={String(kpis?.contacted ?? 0)} sub={`of ${kpis?.total_conversations ?? 0} total`} />
        <KpiCard label="Resolved" value={String(kpis?.resolved ?? 0)} sub={`${kpis?.rto_count ?? 0} RTO · ${kpis?.opted_out_count ?? 0} opt-out`} />
        <KpiCard
          label="Rescued %"
          value={`${kpis?.rescued_pct ?? 0}%`}
          sub={`${kpis?.rescued_count ?? 0} saved (target >70%)`}
          accent="teal"
        />
        <KpiCard
          label="RTO Rate"
          value={`${kpis?.rto_pct ?? 0}%`}
          sub="target <24% (base 31%)"
        />
        <KpiCard
          label="Median Resolve"
          value={
            kpis?.median_time_to_resolve_minutes != null
              ? `${kpis.median_time_to_resolve_minutes}m`
              : "—"
          }
          sub="target <120m"
        />
        <KpiCard
          label="₹ Cost / Rescue"
          value={`₹${(kpis?.cost_per_rescued_inr ?? 0).toFixed(2)}`}
          sub={`total ₹${(kpis?.total_cost_inr ?? 0).toFixed(2)} · cap ₹10`}
          accent={costOverTarget ? "rose" : "emerald"}
        />
      </section>

      {/* Filters */}
      <section className="px-5 py-2.5 border-b border-[#E1E6E4] bg-[#FAFBFB] flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[200px] max-w-xs">
          <MagnifyingGlass size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[#6E7B77]" />
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search AWB, brand, city, customer..."
            className="w-full pl-8 pr-3 py-1.5 rounded-lg border border-[#D4DCD9] bg-white text-xs focus:outline-none focus:border-[#0F766E]"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="px-2.5 py-1.5 rounded-lg border border-[#D4DCD9] bg-white text-xs"
        >
          <option value="">All Statuses</option>
          <option value="open">Open</option>
          <option value="collecting_address">Collecting Address</option>
          <option value="collecting_details">Collecting Details</option>
          <option value="awaiting_confirmation">Awaiting Confirm</option>
          <option value="resolved">Resolved</option>
          <option value="human_takeover">Human Takeover</option>
          <option value="escalated_ops">Escalated Ops</option>
          <option value="opted_out">Opted Out</option>
          <option value="closed_politely">Closed Politely</option>
        </select>
        <select
          value={reasonFilter}
          onChange={(e) => setReasonFilter(e.target.value)}
          className="px-2.5 py-1.5 rounded-lg border border-[#D4DCD9] bg-white text-xs"
        >
          <option value="">All Reason Codes</option>
          <option value="CUSTOMER_NOT_REACHABLE">CUSTOMER_NOT_REACHABLE</option>
          <option value="ADDRESS_ISSUE">ADDRESS_ISSUE</option>
          <option value="FUTURE_DELIVERY_REQUESTED">FUTURE_DELIVERY_REQUESTED</option>
          <option value="COD_NOT_READY">COD_NOT_READY</option>
          <option value="CUSTOMER_REFUSED">CUSTOMER_REFUSED</option>
        </select>
        <select
          value={langFilter}
          onChange={(e) => setLangFilter(e.target.value)}
          className="px-2.5 py-1.5 rounded-lg border border-[#D4DCD9] bg-white text-xs"
        >
          <option value="">All Languages</option>
          <option value="en">English</option>
          <option value="hinglish">Hinglish</option>
          <option value="hi">Hindi (Devanagari)</option>
          <option value="ta">Tamil</option>
        </select>
        <select
          value={brandFilter}
          onChange={(e) => setBrandFilter(e.target.value)}
          className="px-2.5 py-1.5 rounded-lg border border-[#D4DCD9] bg-white text-xs"
        >
          <option value="">All Brands</option>
          {[
            "Bewakoof",
            "boAt",
            "Bombay Shaving Co",
            "Lenskart Lite",
            "Mamaearth",
            "Plum",
            "Snitch",
            "Sugar Cosmetics",
            "The Souled Store",
            "Wakefit",
          ].map((b) => (
            <option key={b} value={b}>{b}</option>
          ))}
        </select>
      </section>

      {/* Main 3-Pane Workspace */}
      <div className="flex-1 grid grid-cols-1 lg:grid-cols-12 min-h-[540px]">
        {/* Left: Conversation Queue */}
        <aside className="lg:col-span-3 border-r border-[#E1E6E4] bg-white overflow-y-auto max-h-[calc(100dvh-235px)]">
          {conversations.length === 0 ? (
            <div className="p-6 text-center space-y-2">
              <p className="text-sm font-medium text-[#394542]">No NDR conversations yet</p>
              <p className="text-xs text-[#6E7B77]">
                Click <strong>Seed 5 Demos</strong> or <strong>Poll TMS (50/pg)</strong> above to start.
              </p>
            </div>
          ) : (
            conversations.map((c) => {
              const active = c.conversation_id === selectedId;
              return (
                <button
                  key={c.conversation_id}
                  onClick={() => setSelectedId(c.conversation_id)}
                  className={`w-full text-left px-4 py-3 border-b border-[#EEF1F0] transition-colors ${
                    active ? "bg-[#F0F7F6] border-l-2 border-l-[#0F766E]" : "hover:bg-[#FAFBFB]"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-mono font-semibold text-[#11181C] truncate">{c.awb}</span>
                    <span
                      className={`px-1.5 py-0.5 text-[10px] font-mono rounded border ${
                        STATUS_STYLES[c.status] || STATUS_STYLES.open
                      }`}
                    >
                      {c.status.replace(/_/g, " ")}
                    </span>
                  </div>
                  <div className="flex items-center justify-between mt-1">
                    <span className="text-xs text-[#394542] font-medium truncate">
                      {c.brand} · {c.customer_name}
                    </span>
                    <span className="text-[10px] font-mono text-[#6E7B77]">₹{c.cost_inr.toFixed(2)}</span>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5 mt-1.5">
                    <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[#F1F4F3] text-[#4F5D59]">
                      {LANG_LABEL[c.language] || c.language}
                    </span>
                    <span className="text-[10px] font-mono text-[#6E7B77] truncate">{c.reason_code}</span>
                    {c.attempt_no >= 2 && (
                      <span className="text-[10px] font-mono font-semibold px-1 py-0 rounded bg-amber-100 text-amber-800 border border-amber-200">
                        A{c.attempt_no}
                      </span>
                    )}
                    {c.human_takeover && <Lock size={11} className="text-indigo-600" weight="fill" />}
                    {c.voice_fallback_triggered && <PhoneOutgoing size={11} className="text-orange-600" weight="fill" />}
                    {c.tms_write_verified && <CheckCircle size={11} className="text-emerald-600" weight="fill" />}
                  </div>
                </button>
              );
            })
          )}
        </aside>

        {/* Center: Live Thread */}
        <section className="lg:col-span-6 border-r border-[#E1E6E4] flex flex-col bg-[#FAFBFB] max-h-[calc(100dvh-235px)]">
          {!selectedConv ? (
            <div className="flex-1 flex items-center justify-center text-xs text-[#6E7B77] p-8">
              Select a conversation from the queue to inspect messages, take over, or simulate replies.
            </div>
          ) : (
            <>
              <div className="px-4 py-3 bg-white border-b border-[#E1E6E4] flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2">
                    <h2 className="text-sm font-semibold font-mono">{selectedConv.awb}</h2>
                    <span className="text-xs text-[#5B6864]">
                      {selectedConv.brand} · {selectedConv.city} · ₹{selectedConv.cod_amount} ({selectedConv.payment_mode})
                    </span>
                  </div>
                  <p className="text-[11px] font-mono text-[#6E7B77] mt-0.5">
                    {selectedConv.reason_code} · Attempt #{selectedConv.attempt_no} · Reminders: {selectedConv.reminder_count}/1
                    {selectedConv.outcome_action ? ` · Outcome: ${selectedConv.outcome_action}` : ""}
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    onClick={handleReminderTick}
                    title="Simulate no-reply tick (1 reminder -> escalate + voice hook)"
                    className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-[#D4DCD9] bg-white text-[11px] font-medium hover:border-amber-500"
                  >
                    <BellRinging size={13} />
                    No-Reply Tick
                  </button>
                  <button
                    onClick={handleTakeover}
                    className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-[11px] font-medium transition-colors ${
                      selectedConv.human_takeover
                        ? "bg-indigo-600 text-white hover:bg-indigo-700"
                        : "bg-[#11181C] text-white hover:bg-[#2A3532]"
                    }`}
                  >
                    {selectedConv.human_takeover ? (
                      <>
                        <LockOpen size={13} weight="bold" /> Release to AI
                      </>
                    ) : (
                      <>
                        <Lock size={13} weight="bold" /> Human Takeover
                      </>
                    )}
                  </button>
                  <Link
                    href={`/chat/${selectedConv.conversation_id}`}
                    className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-[#0F766E] text-white text-[11px] font-medium hover:bg-[#0D655E]"
                  >
                    Simulator
                    <ArrowSquareOut size={13} />
                  </Link>
                </div>
              </div>

              <div className="flex-1 overflow-y-auto p-4 space-y-3">
                {selectedConv.messages.map((m) => {
                  const isCust = m.sender === "customer";
                  const isOps = m.sender === "human_ops";
                  const wasMasked = (m as { pii_redacted?: boolean }).pii_redacted || (m.masked_text && m.masked_text !== m.text);
                  return (
                    <div key={m.id} className={`flex flex-col ${isCust ? "items-start" : "items-end"}`}>
                      <span className="text-[10px] font-mono text-[#6E7B77] mb-0.5 flex items-center gap-1">
                        {isCust ? "Customer" : isOps ? "Human Ops" : "AI Agent"}
                        {wasMasked && (
                          <span className="px-1 py-0 rounded bg-sky-100 text-sky-700">PII Masked</span>
                        )}
                      </span>
                      <div
                        className={`max-w-[82%] px-3.5 py-2.5 rounded-2xl text-xs leading-relaxed border ${
                          isCust
                            ? "bg-white border-[#DDE3E0] text-[#11181C] rounded-tl-sm"
                            : isOps
                              ? "bg-indigo-600 border-indigo-600 text-white rounded-tr-sm"
                              : "bg-[#E6F4F1] border-[#CBE5DF] text-[#0E3F3B] rounded-tr-sm"
                        }`}
                      >
                        {m.masked_text || m.text}
                      </div>
                    </div>
                  );
                })}
              </div>

              <form onSubmit={handleSendHumanReply} className="p-3 bg-white border-t border-[#E1E6E4] flex gap-2">
                <input
                  value={humanReply}
                  onChange={(e) => setHumanReply(e.target.value)}
                  disabled={selectedConv.opted_out || selectedConv.status === "closed_politely"}
                  placeholder={
                    selectedConv.opted_out
                      ? "Customer opted out — manual replies disabled"
                      : selectedConv.status === "closed_politely"
                        ? "Chat closed politely — manual replies disabled"
                        : "Send manual reply as Ops Lead (locks Human Takeover)..."
                  }
                  className="flex-1 px-3 py-2 rounded-lg border border-[#D4DCD9] text-xs focus:outline-none focus:border-indigo-500 disabled:bg-[#F3F5F4] disabled:text-[#6E7B77]"
                />
                <button
                  type="submit"
                  disabled={selectedConv.opted_out || selectedConv.status === "closed_politely"}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-indigo-600 text-white text-xs font-medium hover:bg-indigo-700 disabled:opacity-50"
                >
                  <PaperPlaneRight size={14} weight="fill" />
                  Send
                </button>
              </form>
            </>
          )}
        </section>

        {/* Right: Immutable Audit Timeline */}
        <aside className="lg:col-span-3 bg-white overflow-y-auto max-h-[calc(100dvh-235px)] p-4">
          <div className="flex items-center justify-between pb-3 mb-3 border-b border-[#EEF1F0]">
            <h3 className="text-xs font-mono uppercase tracking-wider text-[#5B6864]">
              Append-Only Timeline
            </h3>
            {selectedConv?.tms_write_verified && (
              <span className="inline-flex items-center gap-1 text-[10px] font-mono text-emerald-700 bg-emerald-50 px-1.5 py-0.5 rounded border border-emerald-200">
                <UserCheck size={11} /> TMS Verified
              </span>
            )}
          </div>

          {selectedConv?.payment_link && (
            <div className="mb-3 p-2.5 rounded-lg bg-emerald-50 border border-emerald-200 text-[11px] font-mono text-emerald-800 break-all">
              Payment Link: {selectedConv.payment_link}
            </div>
          )}

          {selectedConv?.opted_out && (
            <div className="mb-3 p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-[11px] text-rose-800 flex items-center gap-1.5">
              <ShieldWarning size={15} weight="fill" />
              Customer opted out — reminders &amp; sends blocked.
            </div>
          )}

          {timeline.length === 0 ? (
            <p className="text-xs text-[#6E7B77]">No audit events yet.</p>
          ) : (
            <ol className="relative border-l border-[#E1E6E4] ml-2 space-y-3.5 pl-4">
              {timeline.map((ev) => (
                <li key={ev.id} className="relative">
                  <span
                    className={`absolute -left-[21px] top-1 h-2.5 w-2.5 rounded-full ring-2 ring-white ${
                      EVENT_COLOR[ev.event_type] || "bg-slate-400"
                    }`}
                  />
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[11px] font-mono font-semibold text-[#11181C]">
                      {ev.event_type}
                    </span>
                    <span className="text-[10px] font-mono text-[#6E7B77]">
                      {ev.created_at?.slice(11, 19)}
                    </span>
                  </div>
                  <pre className="mt-1 text-[10px] font-mono text-[#4F5D59] bg-[#F7F8F7] border border-[#EAEFED] rounded p-1.5 overflow-x-auto whitespace-pre-wrap break-all">
                    {JSON.stringify(ev.payload, null, 0)}
                  </pre>
                </li>
              ))}
            </ol>
          )}
        </aside>
      </div>

      <BrandConfigModal open={brandModalOpen} onClose={() => setBrandModalOpen(false)} />
    </div>
  );
}

function KpiCard({
  label,
  value,
  sub,
  accent,
}: {
  label: string;
  value: string;
  sub: string;
  accent?: "teal" | "emerald" | "rose";
}) {
  const valueClass =
    accent === "emerald"
      ? "text-emerald-700"
      : accent === "rose"
        ? "text-rose-600"
        : accent === "teal"
          ? "text-[#0F766E]"
          : "text-[#11181C]";
  return (
    <div className="rounded-xl border border-[#E5EAE8] bg-white px-3.5 py-2.5">
      <p className="text-[11px] font-mono uppercase tracking-wider text-[#6E7B77]">{label}</p>
      <p className={`text-xl font-semibold tracking-tight mt-0.5 ${valueClass}`}>{value}</p>
      <p className="text-[10px] text-[#6E7B77] truncate">{sub}</p>
    </div>
  );
}

export default function OpsPage() {
  return (
    <Suspense fallback={<div className="p-8 text-sm text-[#5B6864]">Loading Ops Console...</div>}>
      <OpsConsoleInner />
    </Suspense>
  );
}
