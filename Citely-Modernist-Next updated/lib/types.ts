// Mirrors the FastAPI response models exactly.

export interface AuthTokenResponse {
  access_token: string
  user_id: string
  email: string
  privacy_policy_accepted: boolean
}

export interface SourceChunk {
  chunk_id: number | string | null
  source: string
  page: number | string | null
  score: number | null
  content: string
}

export interface QueryResponse {
  request_id: string
  answer: string
  sources: SourceChunk[]
  model: string
}

export interface DocumentSummary {
  id: string
  filename: string
  ingested_at: string
  pages: number | null
  indexed_chunks: number | null
}

export interface ChatTurnSummary {
  id: string
  question: string
  answer: string
  sources: SourceChunk[]
  created_at: string
}

export interface HealthStatus {
  status: 'ok' | 'degraded'
  service: string
  qdrant: 'up' | 'down'
  openai: 'up' | 'down'
  collection_name: string | null
}
