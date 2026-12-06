import type { UILang } from "./types";

const BST_TIMEZONE = "Asia/Dhaka";
const MS_PER_DAY = 86_400_000;

const BST_CALENDAR_FORMATTER = new Intl.DateTimeFormat("en-US", {
  timeZone: BST_TIMEZONE,
  year: "numeric",
  month: "numeric",
  day: "numeric",
});

const BST_TIME_FORMATTERS: Record<UILang, Intl.DateTimeFormat> = {
  en: new Intl.DateTimeFormat("en-US", {
    timeZone: BST_TIMEZONE,
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  }),
  bn: new Intl.DateTimeFormat("bn-BD", {
    timeZone: BST_TIMEZONE,
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  }),
};

const BST_SAME_YEAR_DATE_FORMATTERS: Record<UILang, Intl.DateTimeFormat> = {
  en: new Intl.DateTimeFormat("en-US", {
    timeZone: BST_TIMEZONE,
    month: "short",
    day: "numeric",
  }),
  bn: new Intl.DateTimeFormat("bn-BD", {
    timeZone: BST_TIMEZONE,
    month: "short",
    day: "numeric",
  }),
};

const BST_FULL_DATE_FORMATTERS: Record<UILang, Intl.DateTimeFormat> = {
  en: new Intl.DateTimeFormat("en-US", {
    timeZone: BST_TIMEZONE,
    month: "short",
    day: "numeric",
    year: "numeric",
  }),
  bn: new Intl.DateTimeFormat("bn-BD", {
    timeZone: BST_TIMEZONE,
    month: "short",
    day: "numeric",
    year: "numeric",
  }),
};

const BANGLA_DIGITS = ["০", "১", "২", "৩", "৪", "৫", "৬", "৭", "৮", "৯"] as const;

function toBanglaDigits(value: number): string {
  return String(value).replace(/\d/g, (digit) => BANGLA_DIGITS[Number(digit)] ?? digit);
}

function getBstCalendarParts(date: Date): { year: number; dayIndex: number } {
  const parts = BST_CALENDAR_FORMATTER.formatToParts(date);
  let year = 0;
  let month = 1;
  let day = 1;
  for (const part of parts) {
    if (part.type === "year") year = Number(part.value);
    else if (part.type === "month") month = Number(part.value);
    else if (part.type === "day") day = Number(part.value);
  }
  return {
    year,
    dayIndex: Math.floor(Date.UTC(year, month - 1, day) / MS_PER_DAY),
  };
}

function normalizeIntlSpaces(text: string): string {
  return text.replace(/[\u202f\u00a0]/g, " ");
}

/**
 * Format an ISO timestamp in Bangladesh Standard Time (Asia/Dhaka, UTC+6)
 * using natural relative days ("Today", "Yesterday", "2 days ago") alongside
 * the local BST clock time.
 */
export function formatBstDateTime(
  isoString: string | null | undefined,
  lang: UILang = "en",
  nowMs: number = Date.now()
): string {
  if (!isoString) return "";
  const ts = Date.parse(isoString);
  if (Number.isNaN(ts)) return "";

  const targetDate = new Date(ts);
  const nowDate = new Date(nowMs);
  const targetCal = getBstCalendarParts(targetDate);
  const nowCal = getBstCalendarParts(nowDate);
  const dayDiff = nowCal.dayIndex - targetCal.dayIndex;

  const timeStr = normalizeIntlSpaces(BST_TIME_FORMATTERS[lang].format(targetDate));

  let dayLabel: string;
  if (dayDiff === 0) {
    dayLabel = lang === "bn" ? "আজ" : "Today";
  } else if (dayDiff === 1) {
    dayLabel = lang === "bn" ? "গতকাল" : "Yesterday";
  } else if (dayDiff >= 2 && dayDiff <= 6) {
    dayLabel =
      lang === "bn" ? `${toBanglaDigits(dayDiff)} দিন আগে` : `${dayDiff} days ago`;
  } else if (targetCal.year === nowCal.year) {
    dayLabel = normalizeIntlSpaces(BST_SAME_YEAR_DATE_FORMATTERS[lang].format(targetDate));
  } else {
    dayLabel = normalizeIntlSpaces(BST_FULL_DATE_FORMATTERS[lang].format(targetDate));
  }

  return `${dayLabel}, ${timeStr} BST`;
}
