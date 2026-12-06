export type WorkspaceTab = "news" | "editorials" | "notebook";
export type EditorialScope = "bangladesh" | "international";
export type EditorialLanguage = "en" | "bn";

export type PriorityTier = "must_read" | "high_value" | "worth_reading" | "skim_later";
export type AuthorType =
  | "editorial_board"
  | "academic_economist"
  | "think_tank_analyst"
  | "diplomat_practitioner"
  | "journalist_columnist"
  | "contributor";
export type AnalyticalMode =
  | "data_policy"
  | "geopolitical_brief"
  | "institutional_editorial"
  | "conceptual_explainer"
  | "critical_opinion";
export type BcsPaperFit =
  | "essay"
  | "bd_affairs"
  | "ir_conceptual"
  | "ir_empirical"
  | "ir_policy_brief";
export type GradingSource = "heuristic" | "llm";
export type EditorialSort =
  | "score"
  | "newest"
  | "bd_relevance"
  | "global_influence"
  | "analytical_depth";

export const PRIORITY_TIER_ORDER: PriorityTier[] = [
  "must_read",
  "high_value",
  "worth_reading",
  "skim_later",
];

export const PRIORITY_TIER_META: Record<
  PriorityTier,
  { id: PriorityTier; label: string; range: string; description: string }
> = {
  must_read: {
    id: "must_read",
    label: "Must Read",
    range: "80-100",
    description: "Essential reading for Bangladesh affairs, policy, or international relations",
  },
  high_value: {
    id: "high_value",
    label: "High Value",
    range: "65-79",
    description: "Strong policy or geopolitical analysis with reusable arguments",
  },
  worth_reading: {
    id: "worth_reading",
    label: "Worth Reading",
    range: "45-64",
    description: "Useful secondary perspective or background reading",
  },
  skim_later: {
    id: "skim_later",
    label: "Skim Later",
    range: "0-44",
    description: "Niche topic or lower regional relevance",
  },
};

export const AUTHOR_TYPE_ORDER: AuthorType[] = [
  "editorial_board",
  "academic_economist",
  "think_tank_analyst",
  "diplomat_practitioner",
  "journalist_columnist",
  "contributor",
];

export const AUTHOR_TYPE_META: Record<AuthorType, { id: AuthorType; label: string }> = {
  editorial_board: { id: "editorial_board", label: "Editorial Board" },
  academic_economist: { id: "academic_economist", label: "Academic / Economist" },
  think_tank_analyst: { id: "think_tank_analyst", label: "Think Tank / Analyst" },
  diplomat_practitioner: { id: "diplomat_practitioner", label: "Diplomat / Practitioner" },
  journalist_columnist: { id: "journalist_columnist", label: "Journalist / Columnist" },
  contributor: { id: "contributor", label: "Contributor" },
};

export const ANALYTICAL_MODE_ORDER: AnalyticalMode[] = [
  "data_policy",
  "geopolitical_brief",
  "institutional_editorial",
  "conceptual_explainer",
  "critical_opinion",
];

export const ANALYTICAL_MODE_META: Record<
  AnalyticalMode,
  { id: AnalyticalMode; label: string }
> = {
  data_policy: { id: "data_policy", label: "Data-Driven Policy" },
  geopolitical_brief: { id: "geopolitical_brief", label: "Strategic Brief" },
  institutional_editorial: { id: "institutional_editorial", label: "Institutional Editorial" },
  conceptual_explainer: { id: "conceptual_explainer", label: "Conceptual Explainer" },
  critical_opinion: { id: "critical_opinion", label: "Critical Commentary" },
};

export const BCS_PAPER_ORDER: BcsPaperFit[] = [
  "essay",
  "bd_affairs",
  "ir_conceptual",
  "ir_empirical",
  "ir_policy_brief",
];

export const BCS_PAPER_META: Record<BcsPaperFit, { id: BcsPaperFit; label: string }> = {
  essay: { id: "essay", label: "Essay" },
  bd_affairs: { id: "bd_affairs", label: "Bangladesh Affairs" },
  ir_conceptual: { id: "ir_conceptual", label: "IR Conceptual" },
  ir_empirical: { id: "ir_empirical", label: "IR Empirical" },
  ir_policy_brief: { id: "ir_policy_brief", label: "IR Policy Brief" },
};

export const SORT_OPTIONS: Array<{ id: EditorialSort; label: string }> = [
  { id: "score", label: "Highest Marks" },
  { id: "newest", label: "Newest" },
  { id: "bd_relevance", label: "BD Relevance" },
  { id: "global_influence", label: "Global Influence" },
  { id: "analytical_depth", label: "Analytical Depth" },
];

export type NoteType =
  | "data_stat"
  | "policy_concept"
  | "argument_quote"
  | "vocabulary"
  | "note";

export interface NoteTypeMeta {
  id: NoteType;
  label: string;
  shortLabel: string;
  description: string;
  cssClass: string;
}

export const NOTE_TYPE_ORDER: NoteType[] = [
  "data_stat",
  "policy_concept",
  "argument_quote",
  "vocabulary",
  "note",
];

export const NOTE_TYPE_META: Record<NoteType, NoteTypeMeta> = {
  data_stat: {
    id: "data_stat",
    label: "Data & Stat",
    shortLabel: "Data",
    description: "Figures, percentages, GDP/inflation metrics, and survey findings",
    cssClass: "hl-data_stat",
  },
  policy_concept: {
    id: "policy_concept",
    label: "Policy & Concept",
    shortLabel: "Policy",
    description: "Governance frameworks, reforms, laws, and institutional concepts",
    cssClass: "hl-policy_concept",
  },
  argument_quote: {
    id: "argument_quote",
    label: "Argument & Quote",
    shortLabel: "Argument",
    description: "Core thesis claims, analytical arguments, and quotable lines",
    cssClass: "hl-argument_quote",
  },
  vocabulary: {
    id: "vocabulary",
    label: "Vocabulary",
    shortLabel: "Vocab",
    description: "Precise phrasing, idioms, and high-utility terms for essays",
    cssClass: "hl-vocabulary",
  },
  note: {
    id: "note",
    label: "General Note",
    shortLabel: "Note",
    description: "Personal synthesis, cross-references, and reading reminders",
    cssClass: "hl-note",
  },
};

export interface BcsThemeMeta {
  id: string;
  label: string;
  description: string;
  color: string;
}

export interface EditorialSourceMeta {
  id: string;
  name: string;
  scope: EditorialScope;
  language: EditorialLanguage;
  enabled: boolean;
  last_status: string | null;
  last_articles_found: number;
  last_new_articles: number;
  last_latency_ms: number;
  last_error: string | null;
}

export interface EditorialsMeta {
  refreshing: boolean;
  last_run_at: string | null;
  last_error: string | null;
  grading?: boolean;
  llm_grading_available?: boolean;
  llm_graded_count?: number;
  total_articles_count?: number;
  last_grade_error?: string | null;
  themes: BcsThemeMeta[];
  sources: EditorialSourceMeta[];
}

export interface EditorialGrade {
  total_score: number;
  priority_tier: PriorityTier;
  relevance_score: number;
  bd_relevance: number;
  global_influence: number;
  analytical_depth_score: number;
  author_authority_score: number;
  essay_craft_score: number;
  author_type: AuthorType;
  author_bio: string | null;
  analytical_mode: AnalyticalMode;
  bcs_papers: BcsPaperFit[];
  verdict: string;
  grading_source: GradingSource;
  grading_model: string | null;
  graded_at: string;
}

export interface EditorialArticleSummary {
  id: string;
  source_id: string;
  source_name: string;
  scope: EditorialScope;
  language: EditorialLanguage;
  url: string | null;
  title: string;
  author: string | null;
  published_at: string;
  fetched_at: string;
  word_count: number;
  reading_time_min: number;
  summary: string;
  themes: string[];
  owner_user_id?: string | null;
  is_personal?: boolean;
  is_manual: boolean;
  is_read: boolean;
  is_bookmarked: boolean;
  annotation_count: number;
  grade?: EditorialGrade | null;
}

export interface EditorialAnnotation {
  id: string;
  article_id: string;
  paragraph_index: number;
  start_offset: number;
  end_offset: number;
  quote_text: string;
  note_type: NoteType;
  theme_id: string | null;
  note_body: string;
  created_at: string;
  updated_at: string;
}

export interface EditorialArticleDetail extends EditorialArticleSummary {
  paragraphs: string[];
  annotations: EditorialAnnotation[];
}

export interface NotebookAnnotationItem extends EditorialAnnotation {
  article_title: string;
  source_name: string;
  scope: EditorialScope;
  published_at: string;
  article_url: string | null;
}

export interface ImportUrlPreview {
  title: string;
  source_name: string;
  scope: EditorialScope;
  language: EditorialLanguage;
  url: string;
  author: string | null;
  published_at: string;
  word_count: number;
  reading_time_min: number;
  summary: string;
  paragraphs: string[];
  themes: string[];
}

export type EditorialVisibility = "shared" | "personal";

export interface CreateManualEditorialInput {
  title: string;
  source_name: string;
  scope: EditorialScope;
  language?: EditorialLanguage;
  url?: string | null;
  author?: string | null;
  published_at?: string | null;
  body_text: string;
  themes?: string[];
  visibility?: EditorialVisibility;
}

export interface ImportUrlInput {
  url: string;
  scope?: EditorialScope;
  source_name?: string;
  themes?: string[];
  save?: boolean;
  visibility?: EditorialVisibility;
}

export interface UpdateEditorialInput {
  is_read?: boolean;
  is_bookmarked?: boolean;
  themes?: string[];
  title?: string;
  body_markdown?: string;
}

export interface CreateAnnotationInput {
  article_id: string;
  paragraph_index: number;
  start_offset: number;
  end_offset: number;
  quote_text: string;
  note_type: NoteType;
  theme_id?: string | null;
  note_body?: string;
}

export interface UpdateAnnotationInput {
  note_type?: NoteType;
  theme_id?: string | null;
  note_body?: string;
}

export interface ListEditorialsParams {
  scope?: EditorialScope;
  source_id?: string;
  theme?: string;
  bookmarked?: boolean;
  unread?: boolean;
  priority?: PriorityTier;
  author_type?: AuthorType;
  analytical_mode?: AnalyticalMode;
  bcs_paper?: BcsPaperFit;
  min_score?: number;
  sort?: EditorialSort;
  q?: string;
  limit?: number;
  offset?: number;
}

export interface ListAnnotationsParams {
  article_id?: string;
  theme?: string;
  note_type?: NoteType;
  q?: string;
}

export interface EditorialListResponse {
  total: number;
  articles: EditorialArticleSummary[];
}

export interface AnnotationListResponse {
  total: number;
  annotations: NotebookAnnotationItem[];
}

export interface AnchorRect {
  left: number;
  top: number;
  bottom: number;
  right: number;
  width: number;
  height: number;
}

export type UserRole = "member" | "admin";
export type AuthMode = "neon" | "local_bypass";

export interface UserProfile {
  user_id: string;
  email: string;
  display_name: string;
  bio: string;
  study_focus: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface AdminUserSummary extends UserProfile {
  annotations_count: number;
  personal_editorials_count: number;
}

export interface AuthConfig {
  auth_mode: AuthMode;
  neon_auth_url: string | null;
}

export interface AuthState {
  ready: boolean;
  authMode: AuthMode;
  neonAuthUrl: string | null;
  user: UserProfile | null;
  isAuthenticated: boolean;
  isAdmin: boolean;
  syncNotice: string | null;
  syncRevision: number;
}

export interface VisitorStudyStateEntry {
  is_read: boolean;
  is_bookmarked: boolean;
  updated_at: string;
}

export interface SyncVisitorResponse {
  synced_study_states: number;
  synced_annotations: number;
  skipped_annotations: number;
}
