export interface ChatMessage {
  id: string;
  sender: "agent" | "customer" | "human_ops" | "system";
  text: string;
  masked_text?: string;
  pii_redacted?: boolean;
  language: string;
  created_at: string;
}

export interface Conversation {
  conversation_id: string;
  awb: string;
  ndr_id: string;
  brand: string;
  reason_code: string;
  courier_remark: string;
  attempt_no: number;
  language: string;
  city: string;
  cod_amount: number;
  payment_mode: string;
  customer_name: string;
  status: string;
  outcome_action: string | null;
  pending_action: Record<string, unknown> | null;
  messages: ChatMessage[];
  original_pincode: string;
  reminder_count: number;
  voice_fallback_triggered: boolean;
  human_takeover: boolean;
  human_agent_name: string | null;
  opted_out: boolean;
  tms_write_verified: boolean;
  tms_idempotency_key: string | null;
  payment_link: string | null;
  llm_input_tokens: number;
  llm_output_tokens: number;
  outbound_messages: number;
  voice_fallback_calls: number;
  cost_inr: number;
  attempted_at: string;
  created_at: string;
  updated_at: string;
  resolved_at: string | null;
}

export interface AuditEvent {
  id: number;
  awb: string;
  conversation_id: string | null;
  event_type: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface OpsKPIs {
  total_conversations: number;
  contacted: number;
  resolved: number;
  rescued_count: number;
  rescued_pct: number;
  rto_count: number;
  rto_pct: number;
  opted_out_count: number;
  escalated_count: number;
  human_takeover_count: number;
  voice_fallback_count: number;
  median_time_to_resolve_seconds: number | null;
  median_time_to_resolve_minutes: number | null;
  total_cost_inr: number;
  cost_per_rescued_inr: number;
  cost_target_inr: number;
}

export interface BrandConfig {
  brand: string;
  tone: string;
  allowed_actions: string[];
  languages: string[];
  support_contact: string;
  voice_fallback_enabled: boolean;
}
