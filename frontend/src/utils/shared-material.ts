import { shallowRef, ref } from 'vue';

export interface SharedMaterialSource {
  name: string;
  text?: string;
  attachmentId?: string;
}

export interface SharedMaterialSnapshot {
  identity: string;
  userId: string | null;
  sessionId: string | null;
  generation: number;
  sources: SharedMaterialSource[];
  capturedAt: number;
}

export function cloneSource(src: SharedMaterialSource): SharedMaterialSource {
  return {
    name: src.name,
    text: src.text,
    attachmentId: src.attachmentId,
  };
}

export function cloneSnapshot(snap: SharedMaterialSnapshot | null): SharedMaterialSnapshot | null {
  if (!snap) return null;
  return {
    identity: snap.identity,
    userId: snap.userId,
    sessionId: snap.sessionId,
    generation: snap.generation,
    sources: snap.sources.map(cloneSource),
    capturedAt: snap.capturedAt,
  };
}

export function validateSnapshotSources(sources: SharedMaterialSource[]): SharedMaterialSource[] {
  if (!Array.isArray(sources)) {
    throw new Error('sources must be an array');
  }
  if (sources.length === 0) {
    throw new Error('sources cannot be empty');
  }
  if (sources.length > 3) {
    throw new Error(`sources exceeds limit of 3 (got ${sources.length})`);
  }
  let totalLength = 0;
  for (let i = 0; i < sources.length; i++) {
    const s = sources[i];
    if (!s) {
      throw new Error(`source at index ${i} is invalid`);
    }
    const hasText = typeof s.text === 'string' && s.text.trim().length > 0;
    const hasAttachment = typeof s.attachmentId === 'string' && s.attachmentId.trim().length > 0;
    if (!hasText && !hasAttachment) {
      throw new Error(`source at index ${i} has neither text nor attachmentId`);
    }
    if (s.name) {
      totalLength += s.name.length;
    }
    if (s.text) {
      totalLength += s.text.length;
    }
  }
  if (sources.length > 1) {
    // each source adds `${name}：\n` (2 chars) and between sources `\n\n` (2 chars)
    totalLength += sources.length * 2 + (sources.length - 1) * 2;
  }
  if (totalLength > 12000) {
    throw new Error(`total characters exceed 12000 (got ${totalLength})`);
  }
  return sources;
}

export function createMaterialSnapshot(params: {
  identity: string;
  userId: string | null;
  sessionId: string | null;
  generation: number;
  sources: SharedMaterialSource[];
}): SharedMaterialSnapshot {
  const cleanSources: SharedMaterialSource[] = [];
  for (const src of params.sources || []) {
    if (!src) continue;
    const item: SharedMaterialSource = {
      name: (src.name || '').trim() || '材料',
    };
    if (typeof src.text === 'string' && src.text.trim()) {
      item.text = src.text;
    }
    if (typeof src.attachmentId === 'string' && src.attachmentId.trim()) {
      item.attachmentId = src.attachmentId.trim();
    }
    cleanSources.push(item);
  }

  validateSnapshotSources(cleanSources);

  return {
    identity: params.identity,
    userId: params.userId ?? null,
    sessionId: params.sessionId ?? null,
    generation: params.generation,
    sources: cleanSources.map(cloneSource),
    capturedAt: Date.now(),
  };
}

export function formatSourcesForReview(sources: SharedMaterialSource[]): {
  ok: boolean;
  text: string;
  error?: string;
} {
  if (!Array.isArray(sources) || sources.length === 0) {
    return { ok: false, text: '', error: '无有效材料。' };
  }
  if (sources.length > 3) {
    return { ok: false, text: '', error: '来源数量超出上限（最多3份），无法导入。' };
  }
  // All sources must have non-empty text; mixed text and attachment-only cannot be imported partially
  const hasNonText = sources.some((s) => !s.text || !s.text.trim());
  if (hasNonText) {
    return {
      ok: false,
      text: '',
      error: '材料包含非文本附件，无法完整导入为单文本审阅，请在材料分析中分别使用附件或精简后录入。',
    };
  }

  let combined = '';
  if (sources.length === 1) {
    combined = sources[0]?.text || '';
  } else {
    combined = sources
      .map((s) => `${s.name}：\n${s.text || ''}`)
      .join('\n\n');
  }

  if (combined.length > 12000) {
    return {
      ok: false,
      text: '',
      error: `上次材料总字数（${combined.length}字）超过上限（12000字），无法自动填充，请手动选择精简内容。`,
    };
  }
  return { ok: true, text: combined };
}

export function prepareDocumentFacts(snapshot: SharedMaterialSnapshot): {
  ok: boolean;
  facts: string;
  error?: string;
} {
  if (!snapshot || !Array.isArray(snapshot.sources) || snapshot.sources.length === 0) {
    return { ok: false, facts: '', error: '无有效材料。' };
  }
  if (snapshot.sources.length > 3) {
    return { ok: false, facts: '', error: '来源数量超出上限（最多3份），无法导入。' };
  }

  const hasNonText = snapshot.sources.some((s) => !s.text || !s.text.trim());
  if (hasNonText) {
    return {
      ok: false,
      facts: '',
      error: '材料包含非文本附件，无法完整导入事实经过，请精简文本后手动录入。',
    };
  }

  let combined = '';
  if (snapshot.sources.length === 1) {
    combined = snapshot.sources[0]?.text || '';
  } else {
    combined = snapshot.sources
      .map((s) => `${s.name}：\n${s.text || ''}`)
      .join('\n\n');
  }

  if (combined.length > 4000) {
    return {
      ok: false,
      facts: '',
      error: `上次材料总字数（${combined.length}字）超过事实经过上限（4000字），无法直接导入，请在原文中精简后再试。`,
    };
  }
  return { ok: true, facts: combined };
}

export interface MaterialStore {
  readonly revision: number;
  get(
    identity: string,
    userId: string | null,
    sessionId: string | null,
    generation: number
  ): SharedMaterialSnapshot | null;
  set(snapshot: SharedMaterialSnapshot): void;
  hasValidSnapshot(
    identity: string,
    userId: string | null,
    sessionId: string | null,
    generation: number
  ): boolean;
  captureIfValid(params: {
    identity: string;
    userId: string | null;
    sessionId: string | null;
    generation: number;
    sources: SharedMaterialSource[];
  }): boolean;
  clear(): void;
  getRevision(): number;
}

export function createMaterialStore(): MaterialStore {
  const memorySnapshot = shallowRef<SharedMaterialSnapshot | null>(null);
  const revision = ref(0);

  function isMatch(
    snap: SharedMaterialSnapshot | null,
    identity: string,
    userId: string | null,
    sessionId: string | null,
    generation: number
  ): snap is SharedMaterialSnapshot {
    if (!snap) return false;
    return (
      snap.identity === identity &&
      snap.userId === (userId ?? null) &&
      snap.sessionId === (sessionId ?? null) &&
      snap.generation === generation
    );
  }

  return {
    get revision() {
      return revision.value;
    },
    getRevision() {
      return revision.value;
    },
    get(identity, userId, sessionId, generation) {
      void revision.value;
      if (isMatch(memorySnapshot.value, identity, userId, sessionId, generation)) {
        return cloneSnapshot(memorySnapshot.value);
      }
      return null;
    },
    set(snapshot) {
      memorySnapshot.value = cloneSnapshot(snapshot);
      revision.value++;
    },
    hasValidSnapshot(identity, userId, sessionId, generation) {
      void revision.value;
      if (!isMatch(memorySnapshot.value, identity, userId, sessionId, generation)) {
        return false;
      }
      return Boolean(
        memorySnapshot.value.sources &&
          memorySnapshot.value.sources.length > 0 &&
          memorySnapshot.value.sources.every(
            (s) => Boolean(s.text && s.text.trim()) || Boolean(s.attachmentId)
          )
      );
    },
    captureIfValid(params) {
      const inputSources = params.sources || [];
      if (inputSources.length === 0 || inputSources.length > 3) {
        return false;
      }
      const allValid = inputSources.every(
        (s) =>
          (typeof s.text === 'string' && s.text.trim().length > 0) ||
          (typeof s.attachmentId === 'string' && s.attachmentId.trim().length > 0)
      );
      if (!allValid) {
        return false;
      }

      try {
        const snap = createMaterialSnapshot({
          identity: params.identity,
          userId: params.userId,
          sessionId: params.sessionId,
          generation: params.generation,
          sources: inputSources,
        });
        memorySnapshot.value = snap;
        revision.value++;
        return true;
      } catch {
        return false;
      }
    },
    clear() {
      memorySnapshot.value = null;
      revision.value++;
    },
  };
}

export const sharedMaterialStore = createMaterialStore();
