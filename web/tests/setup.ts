import { afterEach } from "vitest";

if (
  typeof globalThis.localStorage === "undefined" ||
  typeof globalThis.localStorage?.clear !== "function"
) {
  const store = new Map<string, string>();
  const memoryStorage: Storage = {
    get length() {
      return store.size;
    },
    clear() {
      store.clear();
    },
    getItem(key: string) {
      return store.get(key) ?? null;
    },
    key(index: number) {
      return Array.from(store.keys())[index] ?? null;
    },
    removeItem(key: string) {
      store.delete(key);
    },
    setItem(key: string, value: string) {
      store.set(key, String(value));
    },
  };
  Object.defineProperty(globalThis, "localStorage", {
    value: memoryStorage,
    configurable: true,
    writable: true,
  });
}

if (!document.querySelector('meta[name="color-scheme"]')) {
  const meta = document.createElement("meta");
  meta.name = "color-scheme";
  meta.content = "light dark";
  document.head.appendChild(meta);
}

// jsdom does not implement HTMLDialogElement.showModal/close or window.scrollTo natively
if (typeof HTMLDialogElement !== "undefined") {
  if (!HTMLDialogElement.prototype.showModal) {
    HTMLDialogElement.prototype.showModal = function () {
      this.setAttribute("open", "");
    };
  }
  if (!HTMLDialogElement.prototype.close) {
    HTMLDialogElement.prototype.close = function () {
      this.removeAttribute("open");
      this.dispatchEvent(new Event("close"));
    };
  }
}

if (typeof window !== "undefined") {
  Object.defineProperty(window, "scrollTo", {
    value: () => {},
    configurable: true,
    writable: true,
  });
}

afterEach(() => {
  if (typeof localStorage !== "undefined" && typeof localStorage.clear === "function") {
    localStorage.clear();
  }
  if (typeof sessionStorage !== "undefined" && typeof sessionStorage.clear === "function") {
    sessionStorage.clear();
  }
  if (typeof window !== "undefined" && window.location.hash) {
    window.history.replaceState(null, "", "#");
  }
});
