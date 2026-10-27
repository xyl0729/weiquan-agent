import { safeFetch, ApiError, responseError } from './http.js';

export type SkillAction =
  | 'crosscheck'
  | 'materials'
  | 'contracts'
  | 'documents'
  | 'laws'
  | 'timeline'
  | 'issues'
  | 'evidence-gaps'
  | 'reply-analysis'
  | 'comparison'
  | 'negotiation';

export interface SkillItem {
  id: string;
  title: string;
  description: string;
  category: string;
  action: SkillAction;
  requires_ai: boolean;
}

export interface SkillsResponse {
  version: number;
  skills: SkillItem[];
}

export const DEFAULT_SKILLS: SkillItem[] = [
  {
    id: 'material-crosscheck',
    title: '多材料交叉核对',
    description: '对照合同、转账与聊天中的差异和证据缺口，逐项查看原文出处。',
    category: '材料分析',
    action: 'crosscheck',
    requires_ai: true,
  },
  {
    id: 'material-review',
    title: '材料审阅',
    description: '梳理材料事实、证据用途和待核对问题。',
    category: '材料分析',
    action: 'materials',
    requires_ai: false,
  },
  {
    id: 'contract-review',
    title: '合同约定审查',
    description: '查看具体约定和履约分歧，整理核对问题与修改建议。',
    category: '材料分析',
    action: 'contracts',
    requires_ai: false,
  },
  {
    id: 'document-drafting',
    title: '文书起草',
    description: '根据实际经过和诉求起草退款、催款、投诉申请或情况说明。',
    category: '文书沟通',
    action: 'documents',
    requires_ai: false,
  },
  {
    id: 'law-search',
    title: '法规查询',
    description: '检索本地已收录的法规与条文，并核对官方出处。',
    category: '法律查询',
    action: 'laws',
    requires_ai: false,
  },
  {
    id: 'timeline',
    title: '事件时间线',
    description: '把零散经过整理成有原文出处的事件表，标出不明时间和待核对事项。',
    category: '材料分析',
    action: 'timeline',
    requires_ai: true,
  },
  {
    id: 'issues',
    title: '争议焦点提炼',
    description: '梳理各方说法、真正需要解决的问题和待核实事实。',
    category: '争议处理',
    action: 'issues',
    requires_ai: true,
  },
  {
    id: 'evidence-gaps',
    title: '证据缺口检查',
    description: '对照诉求查看已有线索、缺少的材料及拟证明目的。',
    category: '争议处理',
    action: 'evidence-gaps',
    requires_ai: true,
  },
  {
    id: 'reply-analysis',
    title: '对方答复分析',
    description: '逐项拆解对方的回复，整理核对问题、回应方向与所需证据。',
    category: '文书沟通',
    action: 'reply-analysis',
    requires_ai: true,
  },
  {
    id: 'document-comparison',
    title: '文书版本对比',
    description: '逐行对比前后文书内容，清晰展示新增、删除与修改，提供行号与变更跳转。',
    category: '材料分析',
    action: 'comparison',
    requires_ai: false,
  },
  {
    id: 'negotiation',
    title: '协商沟通准备',
    description: '结合材料提炼待核对问题与下一步动作，生成可编辑的沟通消息草稿。',
    category: '文书沟通',
    action: 'negotiation',
    requires_ai: true,
  },
];

const VALID_ACTIONS: SkillAction[] = [
  'crosscheck',
  'materials',
  'contracts',
  'documents',
  'laws',
  'timeline',
  'issues',
  'evidence-gaps',
  'reply-analysis',
  'comparison',
  'negotiation',
];

export function validateSkillsResponse(data: unknown): SkillsResponse {
  if (!data || typeof data !== 'object') {
    throw new ApiError({
      code: 'invalid_response',
      message: 'Skills response must be an object',
      userMessage: '获取技能目录响应异常。',
    });
  }

  const raw = data as Record<string, unknown>;
  const version = typeof raw.version === 'number' ? raw.version : 1;

  if (!Array.isArray(raw.skills)) {
    throw new ApiError({
      code: 'invalid_response',
      message: 'Skills must be an array',
      userMessage: '获取技能目录格式异常。',
    });
  }

  const skills: SkillItem[] = [];
  for (const s of raw.skills) {
    if (!s || typeof s !== 'object') continue;
    const item = s as Record<string, unknown>;

    const id = typeof item.id === 'string' ? item.id.trim() : '';
    const title = typeof item.title === 'string' ? item.title.trim() : '';
    const description = typeof item.description === 'string' ? item.description.trim() : '';
    const category = typeof item.category === 'string' ? item.category.trim() : '其他';
    const action = item.action as SkillAction;
    const requires_ai = Boolean(item.requires_ai);

    if (id && title && VALID_ACTIONS.includes(action)) {
      skills.push({
        id,
        title,
        description,
        category,
        action,
        requires_ai,
      });
    }
  }

  return {
    version,
    skills: skills.length > 0 ? skills : DEFAULT_SKILLS,
  };
}

export async function getSkills(signal?: AbortSignal): Promise<SkillsResponse> {
  try {
    const res = await safeFetch('/api/skills', {
      method: 'GET',
      headers: { Accept: 'application/json' },
      signal,
    });

    if (!res.ok) {
      return {
        version: 1,
        skills: [...DEFAULT_SKILLS],
      };
    }

    const data = await res.json();
    return validateSkillsResponse(data);
  } catch (err: any) {
    if (err?.name === 'AbortError' || signal?.aborted) {
      throw err;
    }
    return {
      version: 1,
      skills: [...DEFAULT_SKILLS],
    };
  }
}

export function filterSkills(skills: SkillItem[], query: string, category: string): SkillItem[] {
  const q = query.trim().toLowerCase();
  const cat = category.trim();

  return skills.filter((s) => {
    const matchesCat = !cat || cat === '全部' || s.category === cat;
    if (!matchesCat) return false;

    if (!q) return true;
    return (
      s.title.toLowerCase().includes(q) ||
      s.description.toLowerCase().includes(q) ||
      s.category.toLowerCase().includes(q)
    );
  });
}
