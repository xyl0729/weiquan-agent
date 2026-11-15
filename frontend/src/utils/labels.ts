import type { Verdict } from '@/api/types';

/**
 * Mapping of verdict codes to human-friendly Chinese labels.
 */
export const VERDICT_LABELS: Record<string, string> = {
  need_more_facts: '仍需核对关键事实',
  ready: '方案已生成',
  escalate: '建议转由专业人员核对复杂争议',
  prominent_renewal_notice_required: '自动续费应在接受服务前和续费日期前显著提醒',
  default_add_on_option_prohibited: '搭售商品或服务不得作为默认同意选项',
  hidden_material_term_requires_review: '未合理提示的重大利害关系格式条款应接受审查',
  counterfeit_sale_prohibited: '销售掺假、以假充真等产品受到明确禁止',
  repair_replace_return_may_apply: '不符合质量要求时可核对修理、更换、退货和损失',
  fraud_compensation_requires_proof: '欺诈增加赔偿须先证明经营者欺诈事实',
  platform_duty_requires_knowledge_and_inaction: '平台责任取决于知道或应知及是否采取必要措施',
  platform_may_answer_for_missing_seller_identity: '平台不能提供卖家真实有效信息时可核对平台赔偿责任',
  administrative_penalty_is_regulatory: '掺假等行政处罚由执法机关依法认定和实施',
  normal_wear_not_compensable: '正常使用损耗通常不承担赔偿责任',
  deduction_lacks_stated_basis: '当前扣减理由和合同依据不足',
  documented_damage_may_support_deduction: '实际损坏及合理费用可能支持相应扣减',
  working_time_limits_apply: '延长工作时间应受每日和每月法定上限约束',
  overtime_pay_rules_apply: '应按加班类型核对相应工资报酬标准',
  forced_overtime_requires_review: '强迫加班和未支付加班费应分别核对',
  timely_full_wage_payment_required: '工资应按月及时足额支付',
  payment_order_may_be_requested: '拖欠劳动报酬可依法核对支付令路径',
  administrative_remedy_available: '可向劳动行政部门反映未付加班费等问题',
  arbitration_limit_requires_calculation: '应核对一年仲裁时效及其中断、中止和特别规则',
  overtime_evidence_rules_apply: '加班事实及单位控制证据应按举证规则核对',
  staged_dispute_resolution: '劳动争议可按协商、调解、仲裁和诉讼路径处理',
  arbitration_venue_rule_applies: '仲裁管辖应核对合同履行地和单位所在地',
  performance_or_refund_supported: '未按约提供培训服务时可核对继续履行或退回预付款',
  written_contract_terms_required: '预付款交易应核对书面合同和退款约定',
  unused_balance_refund_supported: '停业等情形下可要求核对并退还未消费余额',
  stop_collecting_due_to_risk: '重大经营风险可能触发停止收取预付款要求',
  unfair_refund_term_requires_review: '概不退款等格式条款应按消费者权益规则审查',
  consumer_dispute_channels_available: '可按法定消费者争议渠道继续处理',
  renovation_may_be_contract_for_work: '装修关系可按完成工作并交付成果的承揽合同规则核对',
  quality_remedies_may_apply: '装修成果不符合质量要求时可核对修理重作减价或赔偿',
  owner_may_terminate_before_completion: '完工前定作人可核对随时解除及赔偿承揽人损失规则',
  full_contract_performance_required: '双方应按约定全面履行并遵循诚信原则',
  delayed_performance_may_support_termination: '严重迟延且催告后仍未履行主要课程时可核对解除条件',
  foreseeable_loss_rules_apply: '违约损失赔偿应核对实际损失、可得利益和可预见范围',
  penalty_may_be_adjusted_on_request: '约定违约金过高或过低时可依法请求适当调整',
  wrong_delivery_remedy_available: '收到商品与订单不一致时可要求按约补发或采取其他补救措施',
  seven_day_return_requires_check: '网购七天无理由退货条件应逐项核对',
  reasonable_inspection_not_automatic_bar: '合理拆包查验不当然排除无理由退货',
  default_exclusion_not_sufficient: '默认勾选不退不能替代消费者确认',
  quality_remedies_available: '质量不符合要求时可核对退换修等救济',
  durable_goods_evidence_rule: '部分耐用商品六个月内瑕疵适用特别举证规则',
  submitted_order_may_form_contract: '提交订单成功后的合同成立应按法定规则核对',
  eligibility_requires_local_threshold: '小额诉讼适用需同时核对案件性质和当地年度金额标准',
  excluded_case_uses_other_procedure: '法定排除情形不适用小额诉讼程序',
  two_month_trial_period_applies: '小额诉讼通常应在立案后两个月内审结',
  procedure_objection_may_be_raised: '认为程序适用违法时可向人民法院提出异议',
  unused_training_balance_refund_supported: '停业等情形下可核对并主张退还未消费培训费',
  unfair_training_term_requires_review: '限制解除或概不退费条款应接受公平性审查',
  promised_training_quality_requires_check: '实际培训质量应与经营者明示的质量状况相符',
  termination_restoration_rules_apply: '合同解除后可按履行情况核对返还和其他补救措施',
};

/**
 * Mapping of known English enum values to Chinese labels.
 */
export const ENUM_LABELS: Record<string, string> = {
  overtime_compensation: '加班费核算',
  working_time_limit: '工时上限',
  forced_overtime: '强迫加班',
  wage_arrears: '拖欠工资',
  payment_order: '申请支付令',
  administrative_remedy: '劳动监察投诉',
  arbitration_limit: '仲裁时效',
  evidence_burden: '举证责任',
  dispute_path: '维权途径',
  arbitration_jurisdiction: '仲裁管辖',
  workday: '工作日加班',
  rest_day: '休息日加班',
  statutory_holiday: '法定节假日加班',
  mixed: '混合多种加班',
  unknown: '不确定',
  no_reminder: '未提前提醒',
  default_option: '默认勾选',
  hidden_term: '隐藏条款',
  other: '其他',
  counterfeit: '假冒伪劣',
  quality_remedy: '质量问题处理',
  consumer_fraud: '消费欺诈',
  platform_responsibility: '平台责任',
  seller_identity: '卖家主体信息',
  administrative_penalty: '行政处罚',
  no_reason: '无故扣减',
  normal_wear: '正常磨损',
  nail_holes: '墙面钉眼',
  minor_scuff: '轻微划痕',
  real_damage: '实质损坏',
  unpaid_bill: '未缴费用',
  early_exit: '提前退租',
  service_not_provided: '未提供服务',
  missing_written_contract: '缺少书面合同',
  closure: '机构停业',
  business_risk: '经营风险',
  unfair_term: '不公平格式条款',
  dispute_channel: '争议解决途径',
  contract_nature: '合同性质',
  quality_problem: '质量问题',
  owner_termination: '定作人解除',
  full_performance: '全面履行',
  delayed_termination: '迟延履行解除',
  damages: '损失赔偿',
  penalty_adjustment: '违约金调整',
  wrong_delivery: '发错货物',
  seven_day_return: '七天无理由退货',
  unpacked_inspection: '拆包查验',
  default_no_return_option: '默认不可退',
  durable_goods_evidence: '耐用商品举证',
  order_formation: '订单合同成立',
  eligibility: '适用条件',
  excluded_case: '排除情形',
  time_limit: '审理时限',
  objection: '程序异议',
  service_quality: '服务质量不符',
  delayed_service: '迟延开课',
  termination_refund: '解除退费',
  need_more_facts: '需补充关键事实',
  ready: '方案已生成',
  escalate: '建议转专业处理',
  collected: '已备齐',
  missing: '缺失',
  unconfirmed: '待核对',
  confirmed: '已核对',
};

const HAN_REGEX = /\p{Script=Han}/u;
const INTERNAL_CODE_REGEX = /^[a-z][a-z0-9_-]*$/i;

/**
 * Checks whether a string appears to be an internal technical code without Chinese.
 */
export function isInternalCode(str: unknown): boolean {
  if (typeof str !== 'string') return false;
  const trimmed = str.trim();
  if (!trimmed) return false;
  if (HAN_REGEX.test(trimmed)) return false;
  return INTERNAL_CODE_REGEX.test(trimmed);
}

/**
 * Resolves a human-friendly Chinese label for a Verdict object.
 * If the verdict label is a raw internal code or missing, looks up the code in the label map.
 * If no label exists, returns an empty string (never leaking raw internal codes).
 */
export function resolveVerdictLabel(verdict: Verdict | null | undefined): string {
  if (!verdict) return '';
  const label = verdict.label ? verdict.label.trim() : '';
  if (label && !isInternalCode(label)) {
    return label;
  }
  // Try mapping the label or code
  const code = (label || verdict.code || '').trim();
  if (VERDICT_LABELS[code]) {
    return VERDICT_LABELS[code];
  }
  if (ENUM_LABELS[code]) {
    return ENUM_LABELS[code];
  }
  return '';
}

/**
 * Formats a fact value into human-friendly Chinese, converting booleans and known enums.
 * If the value is an unrecognized internal code, returns '' to prevent code leakage.
 */
export function formatFactValue(val: unknown): string {
  if (val === null || val === undefined || val === '') return '';
  if (typeof val === 'boolean') {
    return val ? '是' : '否';
  }
  if (val === 'true') return '是';
  if (val === 'false') return '否';

  if (typeof val === 'string') {
    const trimmed = val.trim();
    if (isInternalCode(trimmed)) {
      if (ENUM_LABELS[trimmed]) return ENUM_LABELS[trimmed];
      if (VERDICT_LABELS[trimmed]) return VERDICT_LABELS[trimmed];
      return ''; // do not show raw internal code without a label
    }
    return trimmed;
  }

  return String(val);
}
