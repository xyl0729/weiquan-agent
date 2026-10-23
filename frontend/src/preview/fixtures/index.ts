import type { ConsultResponse } from "@/api/types";

import degradedPlan from "./degraded_plan.json";
import emergencyGuidance from "./emergency_guidance.json";
import factCollection from "./fact_collection.json";
import followupAnswer from "./followup_answer.json";
import initialPlan from "./initial_plan.json";
import overtimePlan from "./overtime_plan.json";
import planUpdate from "./plan_update.json";
import unverifiedGuidance from "./unverified_guidance.json";

/** 一轮对话：用户原话 + 后端答复。数据由 FakeProvider 生成，成文段落按真实模型风格改写过，仅供设计稿使用。 */
export interface PreviewTurn {
  user_message: string;
  response: ConsultResponse;
}

// JSON 推断出的是宽泛的 string 类型，这里统一收窄为接口类型。
const turn = (raw: unknown): PreviewTurn => raw as PreviewTurn;

export const fixtures = {
  factCollection: turn(factCollection),
  initialPlan: turn(initialPlan),
  degradedPlan: turn(degradedPlan),
  followupAnswer: turn(followupAnswer),
  planUpdate: turn(planUpdate),
  overtimePlan: turn(overtimePlan),
  unverifiedGuidance: turn(unverifiedGuidance),
  emergencyGuidance: turn(emergencyGuidance),
} as const;

/** 方案页主线程：押金案，补充事实 → 正式方案 → 追问。 */
export const depositThread: PreviewTurn[] = [
  fixtures.factCollection,
  fixtures.initialPlan,
  fixtures.followupAnswer,
];
