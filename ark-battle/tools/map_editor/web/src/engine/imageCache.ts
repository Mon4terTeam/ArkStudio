type LoadedEntry =
  | { status: "loading"; img: HTMLImageElement }
  | { status: "ready"; img: HTMLImageElement }
  | { status: "error" };

const cache = new Map<string, LoadedEntry>();
const listeners = new Set<() => void>();

export function subscribeImageLoads(cb: () => void): () => void {
  listeners.add(cb);
  return () => {
    listeners.delete(cb);
  };
}

function notifyAll() {
  for (const cb of listeners) {
    try {
      cb();
    } catch {
      // ignore
    }
  }
}

export function getCachedImage(url: string | undefined | null): HTMLImageElement | null {
  if (!url) return null;
  const existing = cache.get(url);
  if (existing) {
    return existing.status === "ready" ? existing.img : null;
  }
  const img = new Image();
  img.crossOrigin = "anonymous";
  cache.set(url, { status: "loading", img });
  img.onload = () => {
    cache.set(url, { status: "ready", img });
    notifyAll();
  };
  img.onerror = () => {
    cache.set(url, { status: "error" });
  };
  img.src = url;
  return null;
}
