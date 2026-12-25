"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  ArrowRight,
  ChatTeardropText,
  CheckCircle,
  ShieldCheck,
  Stack,
} from "@phosphor-icons/react";
import { api, API_BASE_URL } from "@/lib/api";

export default function HomePage() {
  const [gatewayStatus, setGatewayStatus] = useState<"checking" | "online" | "offline">("checking");
  const [mode, setMode] = useState<string>("");

  useEffect(() => {
    api
      .health()
      .then((h) => {
        setGatewayStatus(h.status === "ok" ? "online" : "offline");
        setMode(h.mode);
      })
      .catch(() => setGatewayStatus("offline"));
  }, []);

  return (
    <main className="min-h-[100dvh] bg-[#F7F8F7] flex flex-col justify-between px-6 py-10">
      <div className="max-w-5xl w-full mx-auto">
        <header className="flex items-center justify-between pb-10 border-b border-[#E3E7E5]">
          <div className="flex items-center gap-2.5">
            <div className="h-9 w-9 rounded-lg bg-[#0F766E] text-white flex items-center justify-center">
              <Stack size={20} weight="bold" />
            </div>
            <div>
              <p className="text-sm font-semibold tracking-tight text-[#11181C]">Dellivery NDR Rescue</p>
              <p className="text-xs text-[#5B6864] font-mono">COD Recovery Platform · v1.0</p>
            </div>
          </div>

          <div className="flex items-center gap-2 px-3 py-1.5 rounded-full border border-[#DDE2E0] bg-white text-xs font-medium">
            <span
              className={`h-2 w-2 rounded-full ${
                gatewayStatus === "online"
                  ? "bg-emerald-500"
                  : gatewayStatus === "offline"
                    ? "bg-rose-500"
                    : "bg-amber-400"
              }`}
            />
            <span className="text-[#394542]">
              {gatewayStatus === "online"
                ? `Gateway Online (${mode || "ready"})`
                : gatewayStatus === "offline"
                  ? `Gateway Unreachable`
                  : "Checking API Gateway"}
            </span>
          </div>
        </header>

        <section className="py-16 grid grid-cols-1 lg:grid-cols-12 gap-12 items-start">
          <div className="lg:col-span-7 space-y-6">
            <p className="text-xs font-mono uppercase tracking-[0.16em] text-[#0F766E]">
              India AI Open · Pilot Command Surface
            </p>
            <h1 className="text-4xl md:text-5xl font-semibold tracking-tight text-[#11181C] leading-[1.08]">
              Rescue failed COD shipments before they turn into costly RTOs.
            </h1>
            <p className="text-base text-[#4F5D59] leading-relaxed max-w-[60ch]">
              Multilingual AI agent speaking English, Hinglish, Hindi (Devanagari), and Tamil — protected
              by deterministic zero-LLM compliance guards, live pincode checks, and idempotent TMS write-backs.
            </p>

            <div className="flex flex-wrap gap-3 pt-2">
              <Link
                href="/ops"
                className="inline-flex items-center gap-2 px-5 py-3 rounded-lg bg-[#0F766E] text-white text-sm font-medium hover:bg-[#0D655E] transition-colors"
              >
                Open Live Ops Console
                <ArrowRight size={16} weight="bold" />
              </Link>
              <Link
                href="/ops?seed=1"
                className="inline-flex items-center gap-2 px-5 py-3 rounded-lg bg-white text-[#11181C] border border-[#D4DCD9] text-sm font-medium hover:border-[#0F766E] transition-colors"
              >
                <ChatTeardropText size={16} weight="bold" />
                Seed 5 Multilingual NDRs
              </Link>
            </div>
          </div>

          <div className="lg:col-span-5 bg-white border border-[#E3E7E5] rounded-2xl p-6 space-y-5">
            <div className="flex items-center justify-between border-b border-[#EEF1F0] pb-4">
              <span className="text-xs font-mono uppercase tracking-wider text-[#5B6864]">
                Pilot Benchmark Targets
              </span>
              <ShieldCheck size={18} className="text-[#0F766E]" weight="duotone" />
            </div>

            <div className="grid grid-cols-2 gap-4">
              <div className="p-3.5 rounded-xl bg-[#F7F8F7] border border-[#EAEFED]">
                <p className="text-xs text-[#5B6864]">RTO Rate Target</p>
                <p className="text-2xl font-semibold tracking-tight mt-1">{"< 24%"}</p>
                <p className="text-[11px] text-[#6E7B77] font-mono mt-0.5">from 31% baseline</p>
              </div>
              <div className="p-3.5 rounded-xl bg-[#F7F8F7] border border-[#EAEFED]">
                <p className="text-xs text-[#5B6864]">Unit Cost Ceiling</p>
                <p className="text-2xl font-semibold tracking-tight mt-1 text-[#0F766E]">{"< ₹10"}</p>
                <p className="text-[11px] text-[#6E7B77] font-mono mt-0.5">₹1.26 rule eval</p>
              </div>
              <div className="p-3.5 rounded-xl bg-[#F7F8F7] border border-[#EAEFED]">
                <p className="text-xs text-[#5B6864]">Re-attempt Success</p>
                <p className="text-2xl font-semibold tracking-tight mt-1">{"> 70%"}</p>
                <p className="text-[11px] text-[#6E7B77] font-mono mt-0.5">from ~35% reached</p>
              </div>
              <div className="p-3.5 rounded-xl bg-[#F7F8F7] border border-[#EAEFED]">
                <p className="text-xs text-[#5B6864]">Eval Accuracy</p>
                <p className="text-2xl font-semibold tracking-tight mt-1">100%</p>
                <p className="text-[11px] text-[#6E7B77] font-mono mt-0.5">300/300 sample pack</p>
              </div>
            </div>

            <div className="space-y-2 pt-1 text-xs text-[#4F5D59]">
              <div className="flex items-center gap-2">
                <CheckCircle size={15} className="text-[#0F766E]" weight="fill" />
                <span>Zero raw PII sent to LLM or audit logs (&lt;PHONE_1&gt;, &lt;ADDR_1&gt;)</span>
              </div>
              <div className="flex items-center gap-2">
                <CheckCircle size={15} className="text-[#0F766E]" weight="fill" />
                <span>Read-after-write idempotency · zero duplicate reschedules</span>
              </div>
              <div className="flex items-center gap-2">
                <CheckCircle size={15} className="text-[#0F766E]" weight="fill" />
                <span>Instant STOP opt-out, abuse close &amp; no-promise filter</span>
              </div>
            </div>
          </div>
        </section>
      </div>

      <footer className="max-w-5xl w-full mx-auto pt-6 border-t border-[#E3E7E5] flex flex-wrap items-center justify-between gap-2 text-xs text-[#6E7B77] font-mono">
        <span>API Gateway: {API_BASE_URL}</span>
        <span>Dellivery Last-Mile Ops · Remote Frontend (Next.js)</span>
      </footer>
    </main>
  );
}
