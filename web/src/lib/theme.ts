const STORAGE_KEY = "color-scheme";

function getSystemScheme(): "light" | "dark" {
  if (typeof window === "undefined" || !window.matchMedia) return "light";
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function getMetaEl(): HTMLMetaElement | null {
  if (typeof document === "undefined") return null;
  return document.querySelector('meta[name="color-scheme"]');
}

export function getEffectiveScheme(): "light" | "dark" {
  const meta = getMetaEl();
  const content = meta?.getAttribute("content");
  if (content === "light" || content === "dark") {
    return content;
  }
  return getSystemScheme();
}

export function toggleColorScheme(): "light" | "dark" {
  const current = getEffectiveScheme();
  const target: "light" | "dark" = current === "dark" ? "light" : "dark";
  const system = getSystemScheme();
  const meta = getMetaEl();

  if (target === system) {
    try {
      localStorage.removeItem(STORAGE_KEY);
    } catch {
      // Ignore restricted storage contexts.
    }
    meta?.setAttribute("content", "light dark");
  } else {
    try {
      localStorage.setItem(STORAGE_KEY, target);
    } catch {
      // Ignore restricted storage contexts.
    }
    meta?.setAttribute("content", target);
  }
  return target;
}

export function initThemeSync(onSchemeChange: (scheme: "light" | "dark") => void): () => void {
  if (typeof window === "undefined") return () => {};

  const onStorage = (event: StorageEvent) => {
    if (event.key !== STORAGE_KEY) return;
    const val = event.newValue;
    const meta = getMetaEl();
    meta?.setAttribute("content", val === "light" || val === "dark" ? val : "light dark");
    onSchemeChange(getEffectiveScheme());
  };

  const media = window.matchMedia?.("(prefers-color-scheme: dark)");
  const onMediaChange = () => {
    // Only update resolved display if no stored override exists (never delete stored override).
    onSchemeChange(getEffectiveScheme());
  };

  window.addEventListener("storage", onStorage);
  media?.addEventListener?.("change", onMediaChange);
  return () => {
    window.removeEventListener("storage", onStorage);
    media?.removeEventListener?.("change", onMediaChange);
  };
}
