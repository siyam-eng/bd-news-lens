export type Language = "bn" | "en";
export type UILang = "en" | "bn";
export type LLMMode = "full" | "fallback_model" | "no_llm";
export type BlindspotType = "single_perspective" | "bangla_only" | "english_only";
export type SourceStatus = "ok" | "partial" | "timeout" | "blocked" | "parse_error" | "disabled";
export type PipelineStage =
  | "idle"
  | "ingesting"
  | "clustering"
  | "ranking"
  | "analyzing"
  | "exporting";

export interface PerspectiveMeta {
  label_en: string;
  label_bn: string;
  color: string;
}

export interface ScoreBreakdown {
  breadth: number;
  diversity: number;
  prominence: number;
  recency: number;
  impact: number;
}

export interface DigestArticleItem {
  id: string;
  source_id: string;
  source_name: string;
  source_name_bn: string;
  language: Language;
  perspective: string;
  title: string;
  snippet: string;
  url: string;
  published_at: string;
  homepage_rank: number | null;
}

export interface StoryCoverage {
  article_count: number;
  unique_orgs: number;
  bangla_count: number;
  english_count: number;
  by_perspective: Record<string, number>;
}

export interface StoryItem {
  cluster_id: string;
  rank: number;
  importance_score: number;
  score_breakdown: ScoreBreakdown;
  topic: string;
  is_blindspot: boolean;
  blindspot_type: BlindspotType | null;
  blindspot_label_en: string | null;
  blindspot_label_bn: string | null;
  headline_en: string | null;
  headline_bn: string | null;
  summary_en: string | null;
  summary_bn: string | null;
  framing_en: string[];
  framing_bn: string[];
  latest_published_at: string;
  coverage: StoryCoverage;
  articles: DigestArticleItem[];
}

export interface SourceHealthItem {
  source_id: string;
  name: string;
  name_bn: string;
  language: Language;
  perspective: string;
  status: SourceStatus;
  articles_found: number;
  new_articles: number;
  latency_ms: number;
  error_message: string | null;
}

export interface DigestStats {
  sources_total: number;
  sources_synced: number;
  articles_in_window: number;
  stories_total: number;
  stories_analyzed: number;
  blindspots_count: number;
  api_calls_made: number;
  cache_hits: number;
}

export interface DigestV1 {
  schema_version: 1;
  generated_at: string;
  generated_at_bst: string;
  llm_mode: LLMMode;
  models_used: {
    embedding: string | null;
    analysis: string | null;
  };
  stats: DigestStats;
  perspectives_meta: Record<string, PerspectiveMeta>;
  source_health: SourceHealthItem[];
  stories: StoryItem[];
}

export interface LocalStatus {
  mode: "local";
  refreshing: boolean;
  stage: PipelineStage;
  stage_detail: string | null;
  last_run_at: string | null;
  last_error: string | null;
  llm_enabled: boolean;
}
