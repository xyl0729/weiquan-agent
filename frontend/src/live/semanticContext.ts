import type { ConsultResponse, Coverage, SessionTurn } from '@/api/types';

export type SemanticContextKind = 'formal' | 'emergency' | 'unverified' | 'fact_collection' | 'unknown';

export interface SemanticContext {
  kind: SemanticContextKind;
  isSuperseded: boolean;
  activePlan: ConsultResponse | null;
  anchorTurnId: string | null;
  activeCoverage: Coverage | null;
  activeTopicLabel: string | null;
}

export function resolveSemanticContext(
  turns?: Array<SessionTurn | ConsultResponse> | null,
  latestResponse?: ConsultResponse | null
): SemanticContext {
  const responses: ConsultResponse[] = [];
  if (Array.isArray(turns)) {
    for (const item of turns) {
      if (!item) continue;
      const turnResponse = 'response' in item ? item.response : item;
      if (turnResponse) responses.push(turnResponse);
    }
  }

  if (latestResponse) {
    const lastResponse = responses.at(-1);
    if (!lastResponse || lastResponse.turn_id !== latestResponse.turn_id) {
      responses.push(latestResponse);
    } else {
      responses[responses.length - 1] = latestResponse;
    }
  }

  if (responses.length === 0) {
    return {
      kind: 'unknown',
      isSuperseded: false,
      activePlan: null,
      anchorTurnId: null,
      activeCoverage: null,
      activeTopicLabel: null,
    };
  }

  let currentKind: SemanticContextKind = 'unknown';
  let latestFormalPlan: ConsultResponse | null = null;
  let anchorTurnId: string | null = null;
  let activeCoverage: Coverage | null = null;

  for (const resp of responses) {
    const kind = resp.turn_kind;
    const mode = resp.coverage?.mode;

    if (kind === 'emergency_guidance' || mode === 'emergency_guidance') {
      currentKind = 'emergency';
      anchorTurnId = resp.turn_id;
      activeCoverage = resp.coverage ?? null;
    } else if (kind === 'unverified_guidance' || mode === 'unverified_guidance') {
      currentKind = 'unverified';
      anchorTurnId = resp.turn_id;
      activeCoverage = resp.coverage ?? null;
    } else if (kind === 'fact_collection' || kind === 'new_case') {
      currentKind = 'fact_collection';
      anchorTurnId = resp.turn_id;
      activeCoverage = resp.coverage ?? null;
      if (kind === 'new_case') {
        latestFormalPlan = null;
      }
    } else if (
      kind === 'initial_plan' ||
      kind === 'plan_update' ||
      Boolean(resp.plan) ||
      Boolean(resp.verdict)
    ) {
      currentKind = 'formal';
      latestFormalPlan = resp;
      anchorTurnId = resp.turn_id;
      activeCoverage = resp.coverage ?? null;
    } else if (mode === 'formal') {
      currentKind = 'formal';
      if (resp.plan) {
        latestFormalPlan = resp;
      }
      anchorTurnId = resp.turn_id;
      activeCoverage = resp.coverage ?? (latestFormalPlan?.coverage ?? null);
    } else {
      if (resp.coverage) {
        activeCoverage = resp.coverage;
      }
      if (currentKind !== 'unknown') {
        anchorTurnId = resp.turn_id;
      }
    }
  }

  const isSuperseded = currentKind === 'emergency' || currentKind === 'unverified' || currentKind === 'fact_collection';
  const rawTopic = activeCoverage?.topic_label?.trim() ?? null;
  const isGenericTopic = Boolean(
    rawTopic &&
    (rawTopic === '你描述的这件事件' ||
     rawTopic === '你描述的这件事情' ||
     rawTopic.startsWith('你描述的这件') ||
     rawTopic === '未分类')
  );
  const activeTopicLabel = isGenericTopic || !rawTopic ? null : rawTopic;

  return {
    kind: currentKind,
    isSuperseded,
    activePlan: isSuperseded ? null : latestFormalPlan,
    anchorTurnId,
    activeCoverage,
    activeTopicLabel,
  };
}
