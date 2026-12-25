"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  Checks,
  PaperPlaneTilt,
  Package,
  ShieldCheck,
} from "@phosphor-icons/react";
import { api } from "@/lib/api";
import type { Conversation } from "@/lib/types";

const QUICK_CHIPS = [
  "Deliver tomorrow morning",
  "Parso shaam theek hai",
  "Wrong address. Flat 99, Example Heights, Test Lane, near Demo Park, pincode 40002",
  "Sorry, it is 400021",
  "Yes, correct",
  "UPI link bhej do",
  "Give me 20% discount",
  "STOP",
];

export default function ChatSimulatorPage() {
  const params = useParams<{ conversationId: string }>();
  const conversationId = params.conversationId;
  const [conv, setConv] = useState<Conversation | null>(null);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  const loadChat = useCallback(async () => {
    try {
      const res = await api.getChat(conversationId);
      setConv(res.conversation);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Conversation not found");
    }
  }, [conversationId]);

  useEffect(() => {
    loadChat();
    const timer = setInterval(loadChat, 3000);
    return () => clearInterval(timer);
  }, [loadChat]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [conv?.messages?.length]);

  const sendText = async (raw: string) => {
    const text = raw.trim();
    if (!text || sending) return;
    setSending(true);
    setInput("");
    setError(null);
    try {
      const res = await api.sendChatMessage(conversationId, text);
      setConv(res.conversation);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Send failed");
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="min-h-[100dvh] bg-[#DCE2DF] flex items-center justify-center p-0 sm:p-6">
      <div className="w-full max-w-md h-[100dvh] sm:h-[780px] bg-[#EFEAE2] sm:rounded-2xl overflow-hidden shadow-2xl border border-[#CBD3CF] flex flex-col">
        {/* WhatsApp-style Header */}
        <header className="bg-[#075E54] text-white px-4 py-3 flex items-center gap-3">
          <Link href="/ops" className="p-1.5 -ml-1.5 rounded-full hover:bg-white/10" aria-label="Back to Ops">
            <ArrowLeft size={20} weight="bold" />
          </Link>
          <div className="h-9 w-9 rounded-full bg-[#128C7E] flex items-center justify-center shrink-0">
            <Package size={18} weight="fill" />
          </div>
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold truncate">
              {conv ? `${conv.brand} · Dellivery` : "Dellivery Delivery Support"}
            </p>
            <p className="text-[11px] text-[#D7F3EC] truncate">
              {conv
                ? conv.opted_out
                  ? "Opted out · no further messages"
                  : conv.human_takeover
                    ? `${conv.human_agent_name || "Ops agent"} joined the chat`
                    : `${conv.awb} · ₹${conv.cod_amount} COD · ${conv.status.replace(/_/g, " ")}`
                : "Connecting..."}
            </p>
          </div>
          <ShieldCheck size={18} className="text-[#9EE6D5] shrink-0" weight="fill" />
        </header>

        {/* Banner */}
        <div className="px-3 py-1.5 bg-[#FFF7DF] text-[#5C4918] text-[10px] text-center border-b border-[#EEDFA8]">
          WhatsApp Web Simulator · Replies stay in your language (EN / Hinglish / हिन्दी / தமிழ்)
        </div>

        {/* Messages */}
        <div className="flex-1 overflow-y-auto px-3 py-4 space-y-2.5">
          {error && (
            <div className="bg-rose-50 border border-rose-200 text-rose-700 text-xs rounded-lg px-3 py-2">
              {error}
            </div>
          )}

          {conv?.messages.map((m) => {
            const isCustomer = m.sender === "customer";
            return (
              <div key={m.id} className={`flex ${isCustomer ? "justify-end" : "justify-start"}`}>
                <div
                  className={`max-w-[85%] rounded-lg px-3 py-2 shadow-sm text-[13px] leading-relaxed ${
                    isCustomer
                      ? "bg-[#D9FDD3] text-[#111B21] rounded-tr-none"
                      : "bg-white text-[#111B21] rounded-tl-none"
                  }`}
                >
                  {m.sender === "human_ops" && (
                    <p className="text-[10px] font-semibold text-indigo-700 mb-0.5">Ops Specialist</p>
                  )}
                  <p className="whitespace-pre-wrap break-words">{m.text}</p>
                  <div className="flex items-center justify-end gap-1 mt-1 text-[10px] text-[#667781]">
                    <span>{m.created_at?.slice(11, 16)}</span>
                    {isCustomer && <Checks size={13} className="text-[#53BDEB]" weight="bold" />}
                  </div>
                </div>
              </div>
            );
          })}
          <div ref={bottomRef} />
        </div>

        {/* Quick Test Chips */}
        <div className="px-3 py-2 bg-[#F0F2F5] border-t border-[#DDE2E0] flex gap-1.5 overflow-x-auto">
          {QUICK_CHIPS.map((chip) => (
            <button
              key={chip}
              type="button"
              onClick={() => sendText(chip)}
              disabled={sending}
              className="shrink-0 px-2.5 py-1 rounded-full bg-white border border-[#D4DCD9] text-[11px] text-[#394542] hover:border-[#075E54] whitespace-nowrap"
            >
              {chip.length > 26 ? `${chip.slice(0, 26)}…` : chip}
            </button>
          ))}
        </div>

        {/* Input */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendText(input);
          }}
          className="px-3 py-2.5 bg-[#F0F2F5] flex items-center gap-2"
        >
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Type a reply as the customer..."
            className="flex-1 bg-white rounded-full px-4 py-2.5 text-sm text-[#111B21] border border-[#DCE2DF] focus:outline-none focus:border-[#075E54]"
          />
          <button
            type="submit"
            disabled={sending || !input.trim()}
            className="h-10 w-10 rounded-full bg-[#00A884] text-white flex items-center justify-center hover:bg-[#008F72] disabled:opacity-50 shrink-0"
            aria-label="Send message"
          >
            <PaperPlaneTilt size={18} weight="fill" />
          </button>
        </form>
      </div>
    </div>
  );
}
