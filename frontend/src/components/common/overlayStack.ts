export type OverlayLockClass = "drawer-open" | "sheet-open";

export interface OverlayStackEntry {
  id: symbol;
  lockClass: OverlayLockClass;
  onKeydown: (e: KeyboardEvent) => void;
}

export interface OverlayStackController {
  push: (entry: OverlayStackEntry) => () => void;
  isTop: (id: symbol) => boolean;
  size: () => number;
}

export function createOverlayStack(): OverlayStackController {
  const stack: OverlayStackEntry[] = [];
  const lockCounts = new Map<OverlayLockClass, number>();
  let listening = false;

  const dispatchTopKeydown = (e: KeyboardEvent) => {
    const top = stack[stack.length - 1];
    if (top) {
      top.onKeydown(e);
    }
  };

  function syncWindowListener() {
    if (typeof window === "undefined") return;
    if (stack.length > 0 && !listening) {
      window.addEventListener("keydown", dispatchTopKeydown);
      listening = true;
    } else if (stack.length === 0 && listening) {
      window.removeEventListener("keydown", dispatchTopKeydown);
      listening = false;
    }
  }

  function acquireLock(lockClass: OverlayLockClass) {
    const next = (lockCounts.get(lockClass) ?? 0) + 1;
    lockCounts.set(lockClass, next);
    if (next === 1 && typeof document !== "undefined" && document.body?.classList) {
      document.body.classList.add(lockClass);
    }
  }

  function releaseLock(lockClass: OverlayLockClass) {
    const current = lockCounts.get(lockClass) ?? 0;
    if (current <= 1) {
      lockCounts.delete(lockClass);
      if (typeof document !== "undefined" && document.body?.classList) {
        document.body.classList.remove(lockClass);
      }
    } else {
      lockCounts.set(lockClass, current - 1);
    }
  }

  function push(entry: OverlayStackEntry): () => void {
    const existingIndex = stack.findIndex((item) => item.id === entry.id);
    if (existingIndex >= 0) {
      stack[existingIndex] = entry;
      return () => releaseById(entry.id);
    }
    stack.push(entry);
    acquireLock(entry.lockClass);
    syncWindowListener();
    let released = false;
    return () => {
      if (released) return;
      released = true;
      releaseById(entry.id);
    };
  }

  function releaseById(id: symbol) {
    const index = stack.findIndex((item) => item.id === id);
    if (index < 0) return;
    const [removed] = stack.splice(index, 1);
    if (removed) {
      releaseLock(removed.lockClass);
    }
    syncWindowListener();
  }

  function isTop(id: symbol): boolean {
    return stack.length > 0 && stack[stack.length - 1]?.id === id;
  }

  function size(): number {
    return stack.length;
  }

  return {
    push,
    isTop,
    size,
  };
}

export const overlayStack = createOverlayStack();
