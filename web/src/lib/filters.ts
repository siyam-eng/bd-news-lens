import type { StoryItem, UILang } from "./types";

export interface FilterCriteria {
  view: "top" | "blindspots";
  topic: string;
  perspective: string;
  query: string;
}

export interface DisplayHeadline {
  text: string;
  lang: UILang;
  fallbackTag: "BN" | "EN" | null;
}

export const TOPIC_LABELS_BN: Record<string, string> = {
  All: "সব",
  Politics: "রাজনীতি",
  Governance: "প্রশাসন",
  Economy: "অর্থনীতি",
  "Foreign Affairs": "পররাষ্ট্র",
  "Law & Order": "আইন-শৃঙ্খলা",
  Society: "সমাজ",
  "Tech & Education": "প্রযুক্তি ও শিক্ষা",
  Sports: "খেলাধুলা",
  Other: "অন্যান্য",
};

export function topicLabel(topic: string, lang: UILang): string {
  if (lang === "bn") {
    return TOPIC_LABELS_BN[topic] ?? topic;
  }
  return topic;
}

export function resolveDisplayHeadline(story: StoryItem, lang: UILang): DisplayHeadline {
  if (lang === "bn") {
    if (story.headline_bn) {
      return { text: story.headline_bn, lang: "bn", fallbackTag: null };
    }
    if (story.headline_en) {
      return { text: story.headline_en, lang: "en", fallbackTag: "EN" };
    }
  } else {
    if (story.headline_en) {
      return { text: story.headline_en, lang: "en", fallbackTag: null };
    }
    if (story.headline_bn) {
      return { text: story.headline_bn, lang: "bn", fallbackTag: "BN" };
    }
  }
  const first = story.articles[0];
  return {
    text: first?.title ?? story.cluster_id,
    lang: first?.language ?? "en",
    fallbackTag: null,
  };
}

export function resolveDisplaySummary(story: StoryItem, lang: UILang): { text: string | null; lang: UILang } {
  if (lang === "bn") {
    if (story.summary_bn) return { text: story.summary_bn, lang: "bn" };
    if (story.summary_en) return { text: story.summary_en, lang: "en" };
    return { text: null, lang: "bn" };
  }
  if (story.summary_en) return { text: story.summary_en, lang: "en" };
  if (story.summary_bn) return { text: story.summary_bn, lang: "bn" };
  return { text: null, lang: "en" };
}

export function resolveDisplayFraming(story: StoryItem, lang: UILang): { items: string[]; lang: UILang } {
  if (lang === "bn") {
    if (story.framing_bn.length > 0) return { items: story.framing_bn, lang: "bn" };
    if (story.framing_en.length > 0) return { items: story.framing_en, lang: "en" };
    return { items: [], lang: "bn" };
  }
  if (story.framing_en.length > 0) return { items: story.framing_en, lang: "en" };
  if (story.framing_bn.length > 0) return { items: story.framing_bn, lang: "bn" };
  return { items: [], lang: "en" };
}

export function filterStories(stories: StoryItem[], criteria: FilterCriteria): StoryItem[] {
  const needle = criteria.query.trim().toLowerCase();

  return stories.filter((story) => {
    if (criteria.view === "blindspots" && !story.is_blindspot) {
      return false;
    }
    if (criteria.topic !== "All" && story.topic !== criteria.topic) {
      return false;
    }
    if (
      criteria.perspective !== "all" &&
      !(criteria.perspective in story.coverage.by_perspective)
    ) {
      return false;
    }
    if (needle) {
      const haystacks = [
        story.headline_en ?? "",
        story.headline_bn ?? "",
        story.summary_en ?? "",
        story.summary_bn ?? "",
        ...story.articles.map((a) => `${a.title} ${a.source_name} ${a.source_name_bn}`),
      ];
      if (!haystacks.some((item) => item.toLowerCase().includes(needle))) {
        return false;
      }
    }
    return true;
  });
}

export function formatRelativeTime(isoString: string, lang: UILang): string {
  const ts = Date.parse(isoString);
  if (Number.isNaN(ts)) return "";
  const diffMins = Math.max(0, Math.floor((Date.now() - ts) / 60000));
  if (diffMins < 1) return lang === "bn" ? "এইমাত্র" : "just now";
  if (diffMins < 60) return lang === "bn" ? `${diffMins}মি আগে` : `${diffMins}m ago`;
  const diffHours = Math.floor(diffMins / 60);
  if (diffHours < 24) return lang === "bn" ? `${diffHours}ঘ আগে` : `${diffHours}h ago`;
  const diffDays = Math.floor(diffHours / 24);
  return lang === "bn" ? `${diffDays}দিন আগে` : `${diffDays}d ago`;
}
