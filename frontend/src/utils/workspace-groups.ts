import type { SkillAction } from '@/api/skills';

export type WorkspaceGroup = 'materials' | 'negotiation' | 'documents' | 'laws' | 'skills';

export type ToolType =
  | 'materials'
  | 'crosscheck'
  | 'timeline'
  | 'issues'
  | 'evidence-gaps'
  | 'negotiation'
  | 'reply-analysis'
  | 'documents'
  | 'comparison'
  | 'laws'
  | 'calculators'
  | 'channels'
  | 'skills';

export type PracticalSkillType =
  | 'timeline'
  | 'issues'
  | 'evidence-gaps'
  | 'reply-analysis'
  | 'negotiation';

export const MATERIALS_TOOLS: ToolType[] = [
  'materials',
  'crosscheck',
  'timeline',
  'issues',
  'evidence-gaps',
];

export const COMMUNICATION_TOOLS: ToolType[] = [
  'negotiation',
  'reply-analysis',
];

export const DOCUMENTS_TOOLS: ToolType[] = [
  'documents',
  'comparison',
];

export const LAWS_TOOLS: ToolType[] = [
  'laws',
  'calculators',
  'channels',
];

export function isPracticalSkill(tool?: unknown): tool is PracticalSkillType {
  return (
    tool === 'timeline' ||
    tool === 'issues' ||
    tool === 'evidence-gaps' ||
    tool === 'reply-analysis' ||
    tool === 'negotiation'
  );
}

export function getToolGroup(tool?: ToolType | string): WorkspaceGroup {
  if (!tool) return 'skills';
  if (tool === 'materials' || tool === 'crosscheck' || tool === 'timeline' || tool === 'issues' || tool === 'evidence-gaps' || tool === 'contracts') {
    return 'materials';
  }
  if (tool === 'negotiation' || tool === 'reply-analysis') {
    return 'negotiation';
  }
  if (tool === 'documents' || tool === 'comparison') {
    return 'documents';
  }
  if (tool === 'laws' || tool === 'calculators' || tool === 'channels') {
    return 'laws';
  }
  return 'skills';
}

export function getSkillGroup(skillId: string, action: SkillAction): WorkspaceGroup {
  if (skillId === 'material-crosscheck' || skillId === 'material-review' || skillId === 'contract-review' || skillId === 'timeline' || skillId === 'issues' || skillId === 'evidence-gaps') {
    return 'materials';
  }
  if (skillId === 'negotiation' || skillId === 'reply-analysis') {
    return 'negotiation';
  }
  if (skillId === 'document-drafting' || skillId === 'document-comparison') {
    return 'documents';
  }
  if (skillId === 'law-search') {
    return 'laws';
  }
  return getToolGroup(action as ToolType);
}

export function isMaterialsGroup(tool?: ToolType | string): boolean {
  return getToolGroup(tool) === 'materials';
}

export function isCommunicationGroup(tool?: ToolType | string): boolean {
  return getToolGroup(tool) === 'negotiation';
}

export function isDocumentsGroup(tool?: ToolType | string): boolean {
  return getToolGroup(tool) === 'documents';
}

export function isLawsGroup(tool?: ToolType | string): boolean {
  return getToolGroup(tool) === 'laws';
}
