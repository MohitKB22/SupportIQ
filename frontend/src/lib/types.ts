export type Ref = { id: string; name: string }
export type Page<T> = { items: T[]; total: number; page: number; page_size: number }
export type Sla = { metric: 'response' | 'resolution'; state: 'on_track' | 'at_risk' | 'breached' | 'paused' | 'met'; due_at: string; remaining_seconds: number; target_seconds: number; completed_at: string | null; business_hours: boolean }
export type TicketRow = {
  id: string; ref: string; subject: string; status: string; priority: string; ticket_type: string; source: string; is_escalated: boolean; category: Ref | null; team: Ref | null; agent: Ref | null
  customer: Ref | null; requester: { name: string } | null; tags: string[]; due_at: string | null; sla: Sla[]; created_at: string; updated_at: string; resolved_at: string | null
}
export type Ticket = TicketRow & {
  description: string; first_responded_at: string | null; closed_at: string | null; custom_fields: { handling_minutes?: number; asset_tag?: string }; contact: { id: string; name: string; email: string; phone: string | null } | null
  allowed_statuses: string[]; linked: { id: string; ref: string; subject: string; status: string; kind: string }[]; can: Record<'update' | 'assign' | 'merge' | 'delete' | 'ai', boolean>
  csat: { rating: number | null; feedback: string | null } | null
}
export type FileRef = { id: string; name: string; size: number }
export type Comment = { id: string; content: string; visibility: 'public' | 'internal'; created_at: string; author: string; from_staff: boolean; mine: boolean; attachments: FileRef[] }
export type TicketEvent = { id: string; type: string; old: Record<string, unknown> | null; new: Record<string, unknown> | null; meta: Record<string, unknown>; actor: string | null; created_at: string }
export type Me = {
  user: { id: string; full_name: string; email: string; is_platform_admin: boolean }; organizations: { id: string; name: string; role: string }[]
  organization: { id: string; name: string; timezone: string; logo_url: string | null; currency: string } | null; membership: { id: string; role: string } | null; permissions: string[]
}
export type Options = {
  categories: (Ref & { parent_id: string | null; team_id: string | null; description: string | null; is_active: boolean })[]; teams: Ref[]; agents: Ref[]; tags: string[]; customers: Ref[]; contacts: (Ref & { customer_id: string })[]; hours: Ref[]
}
export type IncidentRow = { id: string; ref: string; title: string; severity: string; status: string; owner: Ref | null; team: Ref | null; is_escalated: boolean; detected_at: string; resolved_at: string | null }
export type Agent = { id: string; name: string; email: string; role: string; status: string; open: number; assigned: number; resolved: number; response: number | null; resolution: number | null; sla: number | null; csat: number | null; teams?: Ref[] }
export type Count = { name: string; value: number }
export type Note = { id: string; type: string; title: string; message: string; resource_type: string | null; resource_id: string | null; is_read: boolean; created_at: string }
export type Source = { id?: string; kind: 'article' | 'ticket'; title: string; article_id?: string; ticket_id?: string }
export type Resolution = {
  id: string; provider: string; model: string; is_model: boolean; summary: string; created_at: string; feedback: string | null; draft_reply: string; sources: Source[]; missing_information: string[]; sla_risk: { text: string }[]
  actions: { section: 'cause' | 'step'; text: string; basis: string; sources: string[] }[]
}
export type Classification = {
  id: string; provider: string; model: string; is_model: boolean; created_at: string
  predictions: { field: string; value: string; confidence: number | null; explanation: string; decision: string | null; reviewable: boolean }[]
}
