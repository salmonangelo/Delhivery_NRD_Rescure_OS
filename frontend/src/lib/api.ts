import type { AuditEvent, BrandConfig, Conversation, OpsKPIs } from "./types";

export const API_BASE_URL = (
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000"
).replace(/\/$/, "");

export function getOpsWebSocketUrl(): string {
  const wsBase = API_BASE_URL.replace(/^http:/i, "ws:").replace(/^https:/i, "wss:");
  return `${wsBase}/ws/ops`;
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
    cache: "no-store",
  });
  if (!resp.ok) {
    let message = `HTTP ${resp.status}`;
    try {
      const data = await resp.json();
      if (data?.detail) message = String(data.detail);
    } catch {
      // keep HTTP code fallback
    }
    throw new Error(message);
  }
  return resp.json() as Promise<T>;
}

export const api = {
  health: () => apiFetch<{ status: string; mode: string; eval_hooks_enabled: boolean }>("/health"),
  getKpis: () => apiFetch<OpsKPIs>("/api/ops/kpis"),
  listConversations: (filters?: {
    status?: string;
    reason_code?: string;
    language?: string;
    brand?: string;
    q?: string;
  }) => {
    const params = new URLSearchParams();
    if (filters?.status) params.set("status", filters.status);
    if (filters?.reason_code) params.set("reason_code", filters.reason_code);
    if (filters?.language) params.set("language", filters.language);
    if (filters?.brand) params.set("brand", filters.brand);
    if (filters?.q) params.set("q", filters.q);
    const qs = params.toString();
    return apiFetch<{ data: Conversation[] }>(`/api/ops/conversations${qs ? `?${qs}` : ""}`);
  },
  getConversationDetail: (conversationId: string) =>
    apiFetch<{ conversation: Conversation; timeline: AuditEvent[] }>(
      `/api/ops/conversations/${encodeURIComponent(conversationId)}`
    ),
  setTakeover: (conversationId: string, enabled: boolean, agentName = "Fatima (Ops Lead)", reason = "") =>
    apiFetch<{ conversation: Conversation }>(
      `/api/ops/conversations/${encodeURIComponent(conversationId)}/takeover`,
      {
        method: "POST",
        body: JSON.stringify({ enabled, agent_name: agentName, reason }),
      }
    ),
  sendHumanReply: (conversationId: string, text: string, agentName = "Fatima (Ops Lead)") =>
    apiFetch<{ conversation: Conversation }>(
      `/api/ops/conversations/${encodeURIComponent(conversationId)}/reply`,
      {
        method: "POST",
        body: JSON.stringify({ text, agent_name: agentName }),
      }
    ),
  tickReminder: (conversationId: string) =>
    apiFetch<{ conversation: Conversation; result: { action: string; reason?: string } }>(
      `/api/ops/conversations/${encodeURIComponent(conversationId)}/reminder`,
      { method: "POST" }
    ),
  seedDemo: () =>
    apiFetch<{ created: number; conversations: Conversation[] }>("/api/ops/seed-demo", {
      method: "POST",
    }),
  pollTms: (maxPages = 1, limitStart = 5) =>
    apiFetch<{ polled: number; started: number }>("/api/ops/ingest/poll", {
      method: "POST",
      body: JSON.stringify({ max_pages: maxPages, limit_start: limitStart }),
    }),
  createDemoSandboxNdr: (reason_code: string, language: string, customer_name: string) =>
    apiFetch<{ conversation: Conversation }>("/api/ops/sandbox/demo-ndr", {
      method: "POST",
      body: JSON.stringify({ reason_code, language, customer_name }),
    }),
  getChat: (conversationId: string) =>
    apiFetch<{ conversation: Conversation }>(`/api/chat/${encodeURIComponent(conversationId)}`),
  sendChatMessage: (conversationId: string, text: string) =>
    apiFetch<{ conversation: Conversation; messages: { text: string }[] }>(
      `/api/chat/${encodeURIComponent(conversationId)}/messages`,
      {
        method: "POST",
        body: JSON.stringify({ text }),
      }
    ),
  listBrands: () => apiFetch<{ data: BrandConfig[] }>("/api/brands"),
  updateBrand: (cfg: BrandConfig) =>
    apiFetch<BrandConfig>(`/api/brands/${encodeURIComponent(cfg.brand)}`, {
      method: "PUT",
      body: JSON.stringify(cfg),
    }),
};
