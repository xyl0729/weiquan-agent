// Migrated from app/web/js/api.js. Keep the existing response validators and safe error mapping.
const PIPELINE_STATUSES = new Set([
  "need_more_facts",
  "ready",
  "escalate",
]);
const TURN_KINDS = new Set([
  "fact_collection",
  "initial_plan",
  "plan_update",
  "followup_answer",
  "new_case",
  "unverified_guidance",
  "emergency_guidance",
]);
const COVERAGE_MODES = new Set([
  "formal",
  "unverified_guidance",
  "emergency_guidance",
]);
const RISK_FLAGS = new Set([
  "immediate_danger",
  "minor_harm",
  "urgent_medical",
  "suspected_crime",
  "fraud_loss",
  "evidence_loss",
]);
const ATTACHMENT_STATUSES = new Set([
  "processing",
  "review_required",
  "confirmed",
  "failed",
  "bound",
]);
const ATTACHMENT_MEDIA_TYPES = new Set([
  "application/pdf",
  "image/png",
  "image/jpeg",
]);
const EXTRACTION_METHODS = new Set([
  "direct_text",
  "ocr",
  "mixed",
]);
const ATTACHMENT_ERROR_CODES = new Set([
  "attachment_type_unsupported",
  "attachment_type_mismatch",
  "attachment_name_invalid",
  "attachment_pdf_encrypted",
  "attachment_corrupt",
  "attachment_text_empty",
  "attachment_too_large",
  "attachment_page_limit_exceeded",
  "attachment_pixel_limit_exceeded",
  "attachment_extracted_text_too_long",
  "attachment_extraction_timeout",
  "attachment_not_found",
  "attachment_not_reviewable",
  "attachment_not_confirmed",
  "attachment_already_bound",
  "attachment_count_exceeded",
  "attachment_context_too_long",
  "attachment_service_unavailable",
]);
const REVIEW_ATTACHMENT_FIELDS = new Set([
  "id",
  "status",
  "original_name",
  "media_type",
  "size_bytes",
  "page_count",
  "extraction_method",
  "blocks",
  "warnings",
  "confirmed_text",
  "error_code",
]);
const TURN_ATTACHMENT_FIELDS = new Set([
  "id",
  "status",
  "original_name",
  "media_type",
  "size_bytes",
  "page_count",
  "extraction_method",
  "warnings",
  "confirmed_text",
]);
const EXTRACTION_BLOCK_FIELDS = new Set([
  "page_number",
  "block_index",
  "text",
  "confidence",
]);
const ACTION_STATUSES = new Set([
  "pending",
  "in_progress",
  "done",
]);
const SAFE_FILENAME_PATTERN = /^[a-zA-Z0-9_-]+\.md$/;

const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const WARNING_CODE_PATTERN = /^[a-z][a-z0-9_]{1,63}$/;
const USER_STATUSES = new Set([
  "pending_verification",
  "active",
  "disabled",
]);
const USER_ROLES = new Set(["user", "admin"]);
const RUNTIME_IDENTITY_MODES = new Set([
  "local_full_test",
  "account",
]);
const RUNTIME_CONFIG_FIELDS = new Set(["identity_mode"]);
const CONSULT_TIMEOUT_MS = 75_000;
const REGENERATE_TIMEOUT_MS = 255_000;
let csrfToken = "";

export const SAFE_VALIDATION_CODES = new Set([
  "invalid_request",
  "request_validation",
  "invalid_provider",
]);

export class ApiError extends Error {
  constructor({
    code,
    message,
    userMessage,
    status = 0,
    retryable = false,
  }) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.retryable = retryable;
    this.userMessage = userMessage;
  }

  get isValidationRejection() {
    const isClientOrInputStatus =
      this.status === 0 || (this.status >= 400 && this.status < 500 && this.status !== 409);
    return isClientOrInputStatus && SAFE_VALIDATION_CODES.has(this.code);
  }
}

export async function getHealth() {
  return requestJson("/health", {}, validateHealth);
}

export async function getRuntimeConfig() {
  return requestJson(
    "/api/runtime-config?include_limits=true",
    {},
    validateRuntimeConfig,
  );
}

export async function getCaptchaConfig() {
  return requestJson(
    "/api/auth/captcha-config",
    {},
    validateCaptchaConfig,
  );
}

export async function registerAccount({
  email,
  password,
  captchaToken,
  privacyVersion,
}) {
  const body = {
    email,
    password,
    privacy_version: privacyVersion,
    privacy_accepted: true,
  };
  if (captchaToken !== null) {
    body.captcha_token = captchaToken;
  }
  return requestJson(
    "/api/auth/register",
    {
      method: "POST",
      body: JSON.stringify(body),
    },
    validateAccepted,
  );
}

export async function resendVerification(email) {
  return requestJson(
    "/api/auth/resend-verification",
    {
      method: "POST",
      body: JSON.stringify({ email }),
    },
    validateAccepted,
  );
}

export async function verifyEmail({ email, code }) {
  return requestJson(
    "/api/auth/verify",
    {
      method: "POST",
      body: JSON.stringify({ email, code }),
    },
    validateAuthProjection,
  );
}

export async function loginAccount({ email, password }) {
  const projection = await requestJson(
    "/api/auth/login",
    {
      method: "POST",
      body: JSON.stringify({ email, password }),
    },
    validateAuthProjection,
  );
  await refreshCsrfToken();
  return projection;
}

export async function getCurrentAccount() {
  return requestJson(
    "/api/auth/me",
    {},
    validateAuthProjection,
  );
}

export async function refreshCsrfToken() {
  const payload = await requestJson(
    "/api/auth/csrf",
    {},
    validateCsrf,
  );
  csrfToken = payload.csrf_token;
  return csrfToken;
}

export function clearCsrfToken() {
  csrfToken = "";
}

export async function logoutAccount() {
  await requestNoContent(
    "/api/auth/logout",
    { method: "POST" },
  );
  clearCsrfToken();
}

export async function requestPasswordReset(email) {
  return requestJson(
    "/api/auth/forgot-password",
    {
      method: "POST",
      body: JSON.stringify({ email }),
    },
    validateAccepted,
  );
}

export async function resetPassword({ token, newPassword }) {
  await requestNoContent(
    "/api/auth/reset-password",
    {
      method: "POST",
      body: JSON.stringify({
        token,
        new_password: newPassword,
      }),
    },
  );
  clearCsrfToken();
}

export async function startTrial({
  captchaToken = null,
  privacyVersion = "",
  privacyAccepted = false,
} = {}) {
  const body = {};
  if (captchaToken !== null) {
    body.captcha_token = captchaToken;
  }
  if (privacyVersion || privacyAccepted) {
    body.privacy_version = privacyVersion;
    body.privacy_accepted = privacyAccepted;
  }
  return requestJson(
    "/api/trial/start",
    {
      method: "POST",
      body: JSON.stringify(body),
    },
    validateTrialStart,
  );
}

export async function trialConsult({
  message,
  sessionId = null,
  jurisdiction = null,
}) {
  const body = { message };
  if (sessionId !== null) {
    assertUuid(sessionId);
    body.session_id = sessionId;
  }
  if (jurisdiction !== null) {
    body.jurisdiction = jurisdiction;
  }
  return requestConsultJson(
    "/api/trial/consult",
    {
      method: "POST",
      body: JSON.stringify(body),
    },
  );
}

export async function getPrivacyPolicy() {
  return requestJson(
    "/api/privacy",
    {},
    validatePrivacyPolicy,
  );
}

export async function acceptPrivacy(policyVersion) {
  return requestJson(
    "/api/privacy/accept",
    {
      method: "POST",
      body: JSON.stringify({
        context: "consultation",
        policy_version: policyVersion,
      }),
    },
    validatePrivacyPolicy,
  );
}

export async function listSessions(options = {}) {
  const params = new URLSearchParams();
  const q = typeof options?.q === 'string' ? options.q.trim() : '';
  if (q) params.set('q', q);
  const archived = options?.archived;
  if (archived && ['active', 'archived', 'all'].includes(archived)) {
    params.set('archived', archived);
  } else {
    params.set('archived', 'active');
  }
  const query = params.toString();
  return requestJson(`/api/sessions?${query}`, {}, validateSessionList);
}

export async function getSession(sessionId) {
  assertUuid(sessionId);
  return requestJson(
    `/api/sessions/${encodeURIComponent(sessionId)}`,
    {},
    validateSessionDetail,
  );
}

export async function getSessionActions(sessionId) {
  assertUuid(sessionId);
  return requestJson(
    `/api/sessions/${encodeURIComponent(sessionId)}/actions`,
    {},
    validateSessionActions,
  );
}

export async function updateSessionAction(sessionId, payload) {
  assertUuid(sessionId);
  if (!isObject(payload)) {
    throw invalidRequestError("无效的更新请求");
  }
  assertUuid(payload.expected_latest_turn_id);
  assertUuid(payload.plan_turn_id);
  if (!Number.isInteger(payload.order) || payload.order < 1) {
    throw invalidRequestError("order 必须为大于等于 1 的整数");
  }
  if (!Number.isInteger(payload.expected_revision) || payload.expected_revision < 0) {
    throw invalidRequestError("expected_revision 必须为非负整数");
  }
  if (payload.status === undefined && payload.notes === undefined) {
    throw invalidRequestError("至少需要提供 status 或 notes 之一");
  }
  const body = {
    expected_latest_turn_id: payload.expected_latest_turn_id,
    plan_turn_id: payload.plan_turn_id,
    order: payload.order,
    expected_revision: payload.expected_revision,
  };
  if (payload.status !== undefined) {
    if (!ACTION_STATUSES.has(payload.status)) {
      throw invalidRequestError("无效的行动状态");
    }
    body.status = payload.status;
  }
  if (payload.notes !== undefined) {
    if (typeof payload.notes !== 'string' || payload.notes.length > 1000) {
      throw invalidRequestError("办理结果内容格式不正确或超过1000字");
    }
    body.notes = payload.notes;
  }
  return requestJson(
    `/api/sessions/${encodeURIComponent(sessionId)}/actions`,
    {
      method: 'PATCH',
      body: JSON.stringify(body),
    },
    validateSessionActions,
  );
}

export async function getSessionExport(sessionId) {
  assertUuid(sessionId);
  return requestJson(
    `/api/sessions/${encodeURIComponent(sessionId)}/export`,
    {},
    validateSessionExport,
  );
}

export async function getSessionLetter(sessionId, planTurnId = null) {
  assertUuid(sessionId);
  let path = `/api/sessions/${encodeURIComponent(sessionId)}/letter`;
  if (planTurnId !== null && planTurnId !== undefined) {
    assertUuid(planTurnId);
    path += `?plan_turn_id=${encodeURIComponent(planTurnId)}`;
  }
  return requestJson(path, {}, validateSessionLetter);
}

export async function saveSessionLetter(sessionId, payload) {
  assertUuid(sessionId);
  if (!isObject(payload)) {
    throw invalidRequestError("无效的文书保存请求");
  }
  assertUuid(payload.expected_latest_turn_id);
  assertUuid(payload.plan_turn_id);
  if (
    typeof payload.expected_revision !== 'number' ||
    !Number.isInteger(payload.expected_revision) ||
    payload.expected_revision < 0
  ) {
    throw invalidRequestError("缺少或非法的 expected_revision 版本号");
  }
  if (
    typeof payload.title !== 'string' ||
    !payload.title.trim() ||
    payload.title.length > 80
  ) {
    throw invalidRequestError("文书标题格式不正确或超过80字");
  }
  if (
    typeof payload.body !== 'string' ||
    !payload.body.trim() ||
    payload.body.length > 12000
  ) {
    throw invalidRequestError("文书正文格式不正确或超过12000字");
  }
  const body = {
    expected_latest_turn_id: payload.expected_latest_turn_id,
    plan_turn_id: payload.plan_turn_id,
    expected_revision: payload.expected_revision,
    title: payload.title.trim(),
    body: payload.body.replace(/\r\n/g, '\n').replace(/\r/g, '\n'),
  };
  return requestJson(
    `/api/sessions/${encodeURIComponent(sessionId)}/letter`,
    {
      method: 'PATCH',
      body: JSON.stringify(body),
    },
    validateSessionLetter,
  );
}

export async function updateSessionMetadata(sessionId, updates) {
  assertUuid(sessionId);
  if (!isObject(updates)) {
    throw invalidRequestError("无效的更新请求");
  }
  if (typeof updates.expected_revision !== 'number' || !Number.isInteger(updates.expected_revision) || updates.expected_revision < 0) {
    throw invalidRequestError("缺少或非法的 expected_revision 版本号");
  }
  const payload = {
    expected_revision: updates.expected_revision,
  };
  if (updates.title !== undefined) {
    if (updates.title !== null && typeof updates.title !== 'string') {
      throw invalidRequestError("标题格式不正确");
    }
    if (typeof updates.title === 'string' && updates.title.trim().length > 80) {
      throw invalidRequestError("标题不能超过80字");
    }
    payload.title = updates.title;
  }
  if (updates.pinned !== undefined) {
    if (typeof updates.pinned !== 'boolean') {
      throw invalidRequestError("pinned 必须为布尔值");
    }
    payload.pinned = updates.pinned;
  }
  if (updates.archived !== undefined) {
    if (typeof updates.archived !== 'boolean') {
      throw invalidRequestError("archived 必须为布尔值");
    }
    payload.archived = updates.archived;
  }
  return requestJson(
    `/api/sessions/${encodeURIComponent(sessionId)}`,
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    },
    validateSessionSummary,
  );
}

export async function deleteSession(sessionId) {
  assertUuid(sessionId);
  await requestNoContent(
    `/api/sessions/${encodeURIComponent(sessionId)}`,
    { method: "DELETE" },
  );
}

export async function getSessionFacts(sessionId) {
  assertUuid(sessionId);
  return requestJson(
    `/api/sessions/${encodeURIComponent(sessionId)}/facts`,
    {},
    validateSessionFacts,
  );
}

export async function updateSessionFacts(sessionId, payload) {
  assertUuid(sessionId);
  if (!isObject(payload)) {
    throw invalidRequestError("无效的事实提交请求");
  }
  assertUuid(payload.expected_latest_turn_id);
  if (payload.expected_scenario_id !== null && typeof payload.expected_scenario_id !== 'string') {
    throw invalidRequestError("expected_scenario_id 必须为字符串或 null");
  }
  if (!isObject(payload.updates) || Object.keys(payload.updates).length === 0) {
    throw invalidRequestError("updates 不能为空更新");
  }
  for (const [key, val] of Object.entries(payload.updates)) {
    if (!key || typeof key !== 'string') {
      throw invalidRequestError("非法的 key");
    }
    if (val !== null && typeof val !== 'string' && typeof val !== 'number' && typeof val !== 'boolean') {
      throw invalidRequestError(`字段 ${key} 的值必须为标量或 null`);
    }
    if (typeof val === 'number' && !Number.isFinite(val)) {
      throw invalidRequestError(`字段 ${key} 的数值必须为有限数值，不能为 NaN 或 Infinity`);
    }
  }
  return requestJson(
    `/api/sessions/${encodeURIComponent(sessionId)}/facts`,
    {
      method: 'POST',
      body: JSON.stringify({
        expected_latest_turn_id: payload.expected_latest_turn_id,
        expected_scenario_id: payload.expected_scenario_id,
        updates: payload.updates,
      }),
    },
    validateSessionDetail,
  );
}

export async function uploadAttachment(file) {
  if (
    file === null ||
    typeof file !== "object" ||
    typeof file.name !== "string"
  ) {
    throw invalidRequestError("请选择需要上传的文件。");
  }
  const body = new FormData();
  body.append("file", file, file.name);
  return requestJson(
    "/api/attachments",
    {
      method: "POST",
      body,
    },
    validateAttachmentReview,
  );
}

export async function getAttachment(attachmentId) {
  assertUuid(attachmentId);
  return requestJson(
    `/api/attachments/${encodeURIComponent(attachmentId)}`,
    {},
    (value) => validateRequestedAttachment(value, attachmentId),
  );
}

export async function confirmAttachment(
  attachmentId,
  confirmedText,
) {
  assertUuid(attachmentId);
  if (
    typeof confirmedText !== "string" ||
    confirmedText.trim().length === 0
  ) {
    throw invalidRequestError("确认文字不能为空。");
  }
  return requestJson(
    `/api/attachments/${encodeURIComponent(attachmentId)}`,
    {
      method: "PATCH",
      body: JSON.stringify({
        confirmed_text: confirmedText,
      }),
    },
    (value) =>
      validateRequestedAttachment(value, attachmentId, "confirmed"),
  );
}

export async function deleteAttachment(attachmentId) {
  assertUuid(attachmentId);
  await requestNoContent(
    `/api/attachments/${encodeURIComponent(attachmentId)}`,
    { method: "DELETE" },
  );
}

export async function consult({
  message,
  sessionId = null,
  attachmentIds = [],
  custom_provider = null,
  customProvider = null,
  provider_id = null,
  providerId = null,
}) {
  validateAttachmentIds(attachmentIds);
  const body = {
    message,
    attachment_ids: attachmentIds,
  };
  if (sessionId !== null) {
    assertUuid(sessionId);
    body.session_id = sessionId;
  }
  const custom = custom_provider || customProvider;
  const pId = provider_id || providerId;
  if (custom && pId) {
    throw invalidRequestError("平台模型和自有API不能同时选择。");
  }
  if (custom !== null && custom !== undefined) {
    body.custom_provider = custom;
  }
  if (pId !== null && pId !== undefined) {
    body.provider_id = pId;
  }
  return requestConsultJson(
    "/api/consult",
    {
      method: "POST",
      body: JSON.stringify(body),
    },
  );
}

async function requestConsultJson(path, options, timeoutMs = CONSULT_TIMEOUT_MS) {
  const controller = new AbortController();
  const timeoutId = setTimeout(
    () => controller.abort(),
    timeoutMs,
  );
  try {
    return await requestJson(
      path,
      {
        ...options,
        signal: controller.signal,
      },
      validateConsultResponse,
    );
  } catch (error) {
    if (controller.signal.aborted) {
      throw new ApiError({
        code: "consult_timeout",
        message: "Consultation request timed out",
        userMessage: "本次咨询等待时间较长，请稍后重试。",
        retryable: true,
      });
    }
    throw error;
  } finally {
    clearTimeout(timeoutId);
  }
}

async function requestJson(path, options, validate) {
  const response = await safeFetch(path, options);
  if (!response.ok) {
    throw await responseError(response);
  }

  let payload;
  try {
    payload = await response.json();
  } catch {
    throw invalidResponseError();
  }

  try {
    return validate(payload);
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }
    throw invalidResponseError();
  }
}

async function requestNoContent(path, options) {
  const response = await safeFetch(path, options);
  if (!response.ok) {
    throw await responseError(response);
  }
  if (response.status !== 204) {
    throw invalidResponseError();
  }
}

async function safeFetch(path, options) {
  const headers = new Headers(options.headers || {});
  const method = String(options.method || "GET").toUpperCase();
  if (!headers.has("Accept")) {
    headers.set("Accept", "application/json");
  }
  if (
    options.body &&
    !(options.body instanceof FormData) &&
    !headers.has("Content-Type")
  ) {
    headers.set("Content-Type", "application/json");
  }
  if (
    csrfToken &&
    !["GET", "HEAD", "OPTIONS"].includes(method) &&
    !headers.has("X-CSRF-Token")
  ) {
    headers.set("X-CSRF-Token", csrfToken);
  }

  try {
    return await fetch(path, {
      ...options,
      headers,
      cache: "no-store",
      credentials: "same-origin",
    });
  } catch (error) {
    if (
      error?.name === "AbortError" ||
      options.signal?.aborted
    ) {
      throw error;
    }
    throw new ApiError({
      code: "offline",
      message: "Network request failed",
      userMessage: "网络连接异常，请检查网络后重试。",
      retryable: true,
    });
  }
}

async function responseError(response) {
  let code = "request_failed";
  let reviewIssues;
  try {
    const payload = await response.json();
    if (
      isObject(payload) &&
      isObject(payload.detail) &&
      typeof payload.detail.code === "string"
    ) {
      code = payload.detail.code;
      reviewIssues = payload.detail.review_issues;
    }
  } catch {
    // The UI never displays an unstructured response body.
  }

  if (code === "content_review_required" || code === "content_review_unavailable") {
    const categories = {
      unsupported_fact: "事实缺少材料来源支持，请核对原文或补充凭证。",
      role_reversal: "当事人角色或行为主体可能颠倒，请核对是谁提出、支付或承诺。",
      unsupported_commitment: "承诺或责任缺少明确来源，请核对是否作过该项承诺。",
      legal_applicability: "法律依据或适用范围待核对，请补充对应依据与适用事实。",
      missing_condition: "关键适用条件尚不明确，请补充条件是否成立及相应材料。",
      unresolved_request: "关键诉求尚未得到回应，请核对希望解决的问题。",
      source_conflict: "材料记载存在冲突，请核对各方说法与凭证。",
    };
    const messages = [
      "内容核对未完成，本次未生成新结果。输入已保留；如仍显示已有内容，那是此前版本。",
    ];
    if (Array.isArray(reviewIssues)) {
      for (const issue of reviewIssues) {
        if (!isObject(issue) || typeof issue.category !== "string" || !Object.hasOwn(categories, issue.category) || typeof issue.excerpt !== "string") continue;
        const excerpt = Array.from(issue.excerpt).slice(0, 200).join("");
        messages.push(`${messages.length}. ${categories[issue.category]}${excerpt ? ` 待核对摘录：「${excerpt}」` : ""}`);
        if (messages.length === 4) break;
      }
    }
    if (code === "content_review_unavailable") messages.push("生成或核对未能完成，可稍后重试；这不表示您的描述有误。");
    return new ApiError({
      code,
      status: response.status,
      message: "Content review did not approve a new result",
      userMessage: messages.join(" "),
      retryable: code === "content_review_unavailable",
    });
  }

  if (code === "session_not_found") {
    return new ApiError({
      code,
      status: response.status,
      message: "Session not found",
      userMessage: "这条咨询不存在或已经过期。",
    });
  }
  if (code === "provider_unavailable") {
    return new ApiError({
      code,
      status: response.status,
      message: "Consultation service is unavailable",
      userMessage: "咨询服务当前繁忙，请稍后重试。",
      retryable: true,
    });
  }
  const safeMessages = {
    invalid_credentials: "邮箱或密码错误。",
    registration_required: "请先注册或登录后使用此功能。",
    case_entitlement_required: "请先选择案件并开通本案单案专业通行证后再使用此 AI 工具。",
    cross_case_attachment_forbidden: "所选材料已绑定到其他案件，请改选本案材料或改用粘贴文字。",
    csrf_invalid: "页面安全校验已过期，请刷新后重试。",
    same_origin_required: "请求来源校验失败，请刷新页面后重试。",
    registration_capacity_full: "当前公测名额已满。",
    public_registration_closed: "公开注册尚未开放，请稍后再试。",
    captcha_failed: "人机验证未通过，请重新验证。",
    mail_unavailable: "邮件暂时无法发送，请稍后重试。",
    token_invalid: "链接无效或已过期，请重新申请。",
    verification_code_invalid: "邮箱验证码无效或已过期，请核对后重试或重新获取。",
    password_invalid: "密码长度必须为 8 至 128 个字符。",
    email_invalid: "请输入有效的邮箱地址。",
    privacy_acceptance_required: "请先确认当前隐私政策。",
    auth_rate_limited: "操作过于频繁，请稍后重试。",
    trial_unavailable: "当前仅限受邀/已注册账户登录使用，暂未开放匿名试用。",
    trial_model_selection_forbidden: "匿名试用仅支持平台预设模型，不支持自定义或切换模型。",
    trial_identity_required: "请先确认隐私政策并领取试用次数。",
    trial_identity_limit_exceeded: "当前网络环境的试用领取次数已达上限。",
    trial_quota_exceeded: "试用次数已经用完，注册后可继续使用。",
    trial_daily_capacity_exceeded: "今日匿名试用名额已用完，请明天再试。",
    daily_token_quota_exceeded: "今日剩余 token 不足以完成下一步模型调用，请在北京时间零点重置后继续。",
    platform_token_quota_exceeded: "平台今日模型额度已用完，请在北京时间零点重置后再试，或在模型设置中使用自有API。",
    new_work_paused:
      "当前暂停新的咨询和附件上传，请稍后再试。",
    service_capacity_full: "当前咨询排队已满，请稍后再试。",
    case_no_progress:
      "当前信息下没有新的处理步骤。请补充对方回复、新材料、新事件或风险变化后再继续。",
    consultation_conflict:
      "这条咨询刚刚有了更新，请重新提交本次追问。",
    action_conflict:
      "行动记录已被修改或案情已更新，请刷新核对后再保存。",
    letter_conflict:
      "文书已被修改或案情已更新，请刷新核对后重试。",
    workbench_conflict:
      "工作台记录已被修改或案情已更新，请刷新核对后再保存。",
    version_limit_exceeded:
      "当前案件文书版本已达上限（最多20份），无法再创建新版本。",
    version_limit:
      "当前咨询文书与分析版本已达上限（最多20份），无法再创建新版本。建议先下载导出。",
    workbench_size_limit:
      "案件工作台文字总量已达到上限，请先下载保管已有版本并缩短本次内容；原记录未改变。",
    document_request_required:
      "请补充你希望对方或接收单位处理什么，也可以直接在事情经过中说明自己的诉求。",
    provider_rate_limited: "模型服务触发请求限流，请稍后重试。",
    provider_rejected: "模型服务认证或访问被拒绝，请核对密钥或端点权限。",
    provider_timeout: "模型服务请求超时，请稍后重试。",
    provider_busy: "模型服务当前繁忙，请稍后重试。",
    provider_invalid_output: "生成结果未通过格式或内容核对，输入已保留，请重试。",
    provider_configuration: "模型服务配置或端点不正确，请核对参数。",
    provider_network: "模型服务网络连接异常，请稍后重试。",
    circuit_tripped: "模型服务当前不稳定，已触发保护暂停，请稍后重试。",
    invalid_provider: "所选模型服务暂不可用或不受支持，请重新选择模型后再试。",
  };
  if (Object.hasOwn(safeMessages, code)) {
    return new ApiError({
      code,
      status: response.status,
      message: "Application request was rejected",
      userMessage: safeMessages[code],
      retryable: [
        "mail_unavailable",
        "auth_rate_limited",
        "trial_daily_capacity_exceeded",
        "new_work_paused",
        "service_capacity_full",
        "consultation_conflict",
        "provider_rate_limited",
        "provider_busy",
        "provider_timeout",
        "provider_network",
        "circuit_tripped",
      ].includes(code),
    });
  }
  const attachmentMessage = attachmentErrorMessage(code);
  if (attachmentMessage !== null) {
    return new ApiError({
      code,
      status: response.status,
      message: "Attachment request failed",
      userMessage: attachmentMessage,
      retryable: [
        "attachment_extraction_timeout",
        "attachment_service_unavailable",
      ].includes(code),
    });
  }
  if (response.status === 409) {
    return new ApiError({
      code,
      status: response.status,
      message: "Conflict",
      userMessage: safeMessages[code] || "记录已被修改或案情已更新，请刷新核对后重试。",
      retryable: false,
    });
  }
  if (response.status === 429) {
    return new ApiError({
      code,
      status: response.status,
      message: "Rate limit reached",
      userMessage: "当前咨询额度已达到限制，请稍后再试。",
      retryable: true,
    });
  }
  if (response.status === 503) {
    return new ApiError({
      code,
      status: response.status,
      message: "Service unavailable",
      userMessage: "咨询服务暂时不可用，请稍后重试。",
      retryable: true,
    });
  }
  if (response.status >= 500) {
    return new ApiError({
      code,
      status: response.status,
      message: "Server response failed",
      userMessage: "服务处理出现问题，本次未完成的结果没有展示。",
      retryable: true,
    });
  }
  if (response.status === 422) {
    return new ApiError({
      code,
      status: response.status,
      message: "Request validation failed",
      userMessage: "提交的内容无法处理，请检查后重试。",
    });
  }
  return new ApiError({
    code,
    status: response.status,
    message: "Request failed",
    userMessage: "请求没有完成，请稍后重试。",
    retryable: response.status >= 500,
  });
}

function validateHealth(value) {
  const payload = expectObject(value);
  expectString(payload.status);
  const checks = expectObject(payload.checks);
  for (const result of Object.values(checks)) {
    expectString(result);
  }
  return payload;
}

function validateRuntimeConfig(value) {
  const payload = expectObject(value);
  const allowed = new Set(RUNTIME_CONFIG_FIELDS);
  const hasLimits = Object.hasOwn(payload, 'max_message_length') || Object.hasOwn(payload, 'trial_max_message_length');
  if (hasLimits) {
    allowed.add('max_message_length');
    allowed.add('trial_max_message_length');
  }
  if (Object.hasOwn(payload, 'anonymous_trial_enabled')) {
    allowed.add('anonymous_trial_enabled');
  }
  expectExactFields(payload, allowed);
  if (
    Object.hasOwn(payload, 'anonymous_trial_enabled') &&
    typeof payload.anonymous_trial_enabled !== 'boolean'
  ) {
    throw invalidResponseError();
  }
  if (hasLimits && (!Number.isInteger(payload.max_message_length) || payload.max_message_length < 100 || payload.max_message_length > 20000 || !Number.isInteger(payload.trial_max_message_length) || payload.trial_max_message_length < 100 || payload.trial_max_message_length > 3000)) throw invalidResponseError();
  if (!RUNTIME_IDENTITY_MODES.has(payload.identity_mode)) {
    throw invalidResponseError();
  }
  return payload;
}

function validateCaptchaConfig(value) {
  const payload = expectObject(value);
  if (
    typeof payload.enabled !== "boolean" ||
    typeof payload.scene_id !== "string" ||
    typeof payload.prefix !== "string" ||
    payload.region !== "cn" ||
    (
      payload.enabled &&
      (!payload.scene_id.trim() || !payload.prefix.trim())
    ) ||
    (
      !payload.enabled &&
      (payload.scene_id !== "" || payload.prefix !== "")
    )
  ) {
    throw invalidResponseError();
  }
  return payload;
}

function validateAccepted(value) {
  const payload = expectObject(value);
  if (payload.status !== "accepted") {
    throw invalidResponseError();
  }
  return payload;
}

function validateAuthProjection(value) {
  const payload = expectObject(value);
  const user = expectObject(payload.user);
  for (const field of ["id", "email", "created_at"]) {
    expectString(user[field]);
  }
  if (
    !USER_STATUSES.has(user.status) ||
    !USER_ROLES.has(user.role) ||
    (
      user.verified_at !== null &&
      typeof user.verified_at !== "string"
    ) ||
    typeof payload.privacy_acceptance_required !== "boolean"
  ) {
    throw invalidResponseError();
  }
  expectString(payload.privacy_version);
  validateRegisteredQuota(payload.quota);
  return payload;
}

function validateCsrf(value) {
  const payload = expectObject(value);
  if (
    typeof payload.csrf_token !== "string" ||
    payload.csrf_token.length < 32
  ) {
    throw invalidResponseError();
  }
  return payload;
}

function validateTrialStart(value) {
  const payload = expectObject(value);
  assertUuid(payload.identity_id);
  validateTrialQuota(payload.quota);
  return payload;
}

function validatePrivacyPolicy(value) {
  const payload = expectObject(value);
  expectString(payload.version);
  expectString(payload.text);
  return payload;
}

function validateSessionList(value) {
  const payload = expectObject(value);
  if (!Array.isArray(payload.sessions)) {
    throw invalidResponseError();
  }
  payload.sessions.forEach(validateSessionSummary);
  return payload;
}

function validateSessionDetail(value) {
  const payload = expectObject(value);
  validateSessionSummary(payload.session);
  if (!Array.isArray(payload.turns) || payload.turns.length === 0) {
    throw invalidResponseError();
  }
  for (const turn of payload.turns) {
    const item = expectObject(turn);
    assertUuid(item.turn_id);
    expectString(item.user_message);
    expectString(item.created_at);
    validateConsultResponse(item.response);
    if (
      item.response.session_id !== payload.session.session_id ||
      item.response.turn_id !== item.turn_id
    ) {
      throw invalidResponseError();
    }
  }
  return payload;
}

function validateSessionSummary(value) {
  const item = expectObject(value);
  assertUuid(item.session_id);
  expectString(item.title);
  if (item.title.length > 80) {
    throw invalidResponseError();
  }
  if (
    item.scenario_id !== null &&
    typeof item.scenario_id !== "string"
  ) {
    throw invalidResponseError();
  }
  validatePipelineStatus(item.status);
  if (item.pinned === undefined || item.pinned === null) {
    item.pinned = false;
  } else if (typeof item.pinned !== 'boolean') {
    throw invalidResponseError();
  }
  if (item.archived === undefined || item.archived === null) {
    item.archived = false;
  } else if (typeof item.archived !== 'boolean') {
    throw invalidResponseError();
  }
  if (item.metadata_revision === undefined || item.metadata_revision === null) {
    item.metadata_revision = 0;
  } else if (typeof item.metadata_revision !== 'number' || !Number.isInteger(item.metadata_revision) || item.metadata_revision < 0) {
    throw invalidResponseError();
  }
  expectString(item.created_at);
  expectString(item.updated_at);
  expectString(item.expires_at);
  return item;
}

const FACT_FIELD_TYPES = new Set(['string', 'number', 'integer', 'boolean', 'date', 'enum']);
const FACT_REVIEW_STATES = new Set(['unconfirmed', 'confirmed', 'missing']);
const FACT_ALLOWED_KEYS = new Set([
  'key',
  'label',
  'type',
  'value',
  'options',
  'required',
  'review_state',
  'source_turn_id',
  'source_excerpt',
  'attachment_ids',
]);

function validateSessionFacts(value) {
  const payload = expectObject(value);
  assertUuid(payload.session_id);
  if (payload.scenario_id !== null && typeof payload.scenario_id !== 'string') {
    throw invalidResponseError();
  }
  assertUuid(payload.latest_turn_id);
  if (!Array.isArray(payload.fields)) {
    throw invalidResponseError();
  }
  for (const field of payload.fields) {
    const f = expectObject(field);
    for (const k of Object.keys(f)) {
      if (!FACT_ALLOWED_KEYS.has(k)) {
        throw invalidResponseError();
      }
    }
    expectString(f.key);
    if (!f.key.trim()) throw invalidResponseError();
    expectString(f.label);
    expectString(f.type);
    if (!FACT_FIELD_TYPES.has(f.type)) throw invalidResponseError();
    if (typeof f.required !== 'boolean') throw invalidResponseError();
    expectString(f.review_state);
    if (!FACT_REVIEW_STATES.has(f.review_state)) throw invalidResponseError();

    if (f.value !== null) {
      if (f.type === 'boolean') {
        if (typeof f.value !== 'boolean') throw invalidResponseError();
      } else if (f.type === 'number') {
        if (typeof f.value !== 'number' || !Number.isFinite(f.value)) throw invalidResponseError();
      } else if (f.type === 'integer') {
        if (typeof f.value !== 'number' || !Number.isInteger(f.value)) throw invalidResponseError();
      } else if (f.type === 'date') {
        if (typeof f.value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(f.value)) throw invalidResponseError();
      } else {
        if (typeof f.value !== 'string') throw invalidResponseError();
      }
    }

    if (!Array.isArray(f.options)) throw invalidResponseError();
    for (const opt of f.options) {
      const o = expectObject(opt);
      expectString(o.value);
      expectString(o.label);
    }

    if (f.source_turn_id !== null) {
      assertUuid(f.source_turn_id);
    }
    if (f.source_excerpt !== null && typeof f.source_excerpt !== 'string') {
      throw invalidResponseError();
    }
    if (!Array.isArray(f.attachment_ids)) throw invalidResponseError();
    for (const attId of f.attachment_ids) {
      assertUuid(attId);
    }
  }
  return payload;
}

function validateSessionActions(value) {
  const payload = expectObject(value);
  assertUuid(payload.session_id);
  assertUuid(payload.latest_turn_id);
  if (payload.scenario_id !== null && typeof payload.scenario_id !== "string") {
    throw invalidResponseError();
  }
  if (payload.plan_turn_id !== null) {
    assertUuid(payload.plan_turn_id);
  }
  if (payload.unavailable_reason !== null && typeof payload.unavailable_reason !== "string") {
    throw invalidResponseError();
  }
  if (!Array.isArray(payload.actions)) {
    throw invalidResponseError();
  }
  for (const item of payload.actions) {
    const a = expectObject(item);
    if (!Number.isInteger(a.order) || a.order < 1) {
      throw invalidResponseError();
    }
    expectString(a.text);
    if (!ACTION_STATUSES.has(a.status)) {
      throw invalidResponseError();
    }
    if (typeof a.notes !== "string" || a.notes.length > 1000) {
      throw invalidResponseError();
    }
    if (!Number.isInteger(a.revision) || a.revision < 0) {
      throw invalidResponseError();
    }
    if (a.updated_at !== null && (typeof a.updated_at !== "string" || !a.updated_at.trim())) {
      throw invalidResponseError();
    }
    if (a.completed_at !== null && (typeof a.completed_at !== "string" || !a.completed_at.trim())) {
      throw invalidResponseError();
    }
  }
  return payload;
}

function validateSessionExport(value) {
  const payload = expectObject(value);
  assertUuid(payload.session_id);
  assertUuid(payload.latest_turn_id);
  if (payload.plan_turn_id !== null) {
    assertUuid(payload.plan_turn_id);
  }
  expectString(payload.filename);
  if (
    !SAFE_FILENAME_PATTERN.test(payload.filename) ||
    payload.filename.includes("/") ||
    payload.filename.includes("\\")
  ) {
    throw invalidResponseError();
  }
  if (payload.media_type !== "text/markdown") {
    throw invalidResponseError();
  }
  if (typeof payload.content !== "string") {
    throw invalidResponseError();
  }
  expectString(payload.generated_at);
  return payload;
}

function validateSessionLetter(value) {
  const payload = expectObject(value);
  assertUuid(payload.session_id);
  assertUuid(payload.latest_turn_id);
  if (payload.active_plan_turn_id !== null) {
    assertUuid(payload.active_plan_turn_id);
  }
  if (payload.plan_turn_id !== null) {
    assertUuid(payload.plan_turn_id);
  }
  if (typeof payload.is_current !== 'boolean') {
    throw invalidResponseError();
  }
  if (payload.unavailable_reason !== null && typeof payload.unavailable_reason !== 'string') {
    throw invalidResponseError();
  }
  if (payload.source_text !== null && typeof payload.source_text !== 'string') {
    throw invalidResponseError();
  }
  if (!Array.isArray(payload.required_before_send)) {
    throw invalidResponseError();
  }
  for (const item of payload.required_before_send) {
    expectString(item);
  }
  if (payload.draft !== null) {
    const draft = expectObject(payload.draft);
    expectString(draft.title);
    if (!draft.title.trim() || draft.title.length > 80) {
      throw invalidResponseError();
    }
    expectString(draft.body);
    if (draft.body.length > 12000) {
      throw invalidResponseError();
    }
    if (
      typeof draft.revision !== 'number' ||
      !Number.isInteger(draft.revision) ||
      draft.revision < 0
    ) {
      throw invalidResponseError();
    }
    if (draft.updated_at !== null) {
      expectString(draft.updated_at);
    }
  }
  if (!Array.isArray(payload.saved_drafts)) {
    throw invalidResponseError();
  }
  for (const s of payload.saved_drafts) {
    const item = expectObject(s);
    assertUuid(item.plan_turn_id);
    expectString(item.title);
    if (!item.title.trim() || item.title.length > 80) {
      throw invalidResponseError();
    }
    if (
      typeof item.revision !== 'number' ||
      !Number.isInteger(item.revision) ||
      item.revision < 1
    ) {
      throw invalidResponseError();
    }
    expectString(item.updated_at);
    if (typeof item.is_current !== 'boolean') {
      throw invalidResponseError();
    }
  }
  return payload;
}

function validateConsultResponse(value) {
  if (value?.case_facts !== undefined) {
    if (!Array.isArray(value.case_facts) || value.case_facts.length > 20) throw invalidResponseError();
    const keys = new Set();
    for (const fact of value.case_facts) {
      expectObject(fact); expectExactFields(fact, new Set(['key', 'label', 'value']));
      if (typeof fact.key !== 'string' || !/^[a-z][a-z0-9_]{0,99}$/.test(fact.key) || keys.has(fact.key)) throw invalidResponseError();
      keys.add(fact.key);
      if (typeof fact.label !== 'string' || !fact.label.trim() || fact.label.length > 100 || typeof fact.value !== 'string' || !fact.value.trim() || fact.value.length > 300) throw invalidResponseError();
    }
  }
  if (typeof value?.degraded !== "boolean") throw invalidResponseError();
  const payload = expectObject(value);
  assertUuid(payload.session_id);
  assertUuid(payload.turn_id);
  assertUuid(payload.audit_id);
  if (
    !Number.isInteger(payload.followup_round) ||
    payload.followup_round < 0 ||
    payload.followup_round > 2 ||
    typeof payload.can_ask_more !== "boolean"
  ) {
    throw invalidResponseError();
  }
  validatePipelineStatus(payload.status);
  if (!TURN_KINDS.has(payload.turn_kind)) {
    throw invalidResponseError();
  }
  validateStringArray(payload.questions);
  validateStringArray(payload.limitations);

  if (payload.coverage !== null) {
    validateCoverage(payload.coverage);
  }

  if (payload.guidance !== null) {
    validateGuidance(payload.guidance);
  }

  if (payload.verdict !== null) {
    const verdict = expectObject(payload.verdict);
    expectString(verdict.code);
    expectString(verdict.label);
    validatePipelineStatus(verdict.status);
    validateStringArray(verdict.rule_ids);
    expectString(verdict.key_point);
  }

  if (payload.plan !== null) {
    validatePlan(payload.plan);
  }

  if (payload.reply !== null) {
    validateReply(payload.reply);
  }

  if (!Array.isArray(payload.citations)) {
    throw invalidResponseError();
  }
  payload.citations.forEach(validateCitation);
  if (
    !Array.isArray(payload.attachments) ||
    payload.attachments.length > 3
  ) {
    throw invalidResponseError();
  }
  const attachmentIds = payload.attachments.map((attachment) => {
    const item = validateAttachmentTurn(attachment);
    return item.id;
  });
  if (new Set(attachmentIds).size !== attachmentIds.length) {
    throw invalidResponseError();
  }
  validateTurnCombination(payload);

  const usage = expectObject(payload.usage);
  expectString(usage.provider);
  expectString(usage.model);
  if (
    usage.request_id !== null &&
    (
      typeof usage.request_id !== "string" ||
      usage.request_id.length === 0
    )
  ) {
    throw invalidResponseError();
  }
  for (const field of [
    "input_tokens",
    "output_tokens",
    "total_tokens",
  ]) {
    if (!Number.isInteger(usage[field]) || usage[field] < 0) {
      throw invalidResponseError();
    }
  }
  if (
    usage.total_tokens <
      usage.input_tokens + usage.output_tokens ||
    (
      usage.estimated_cost_usd !== null &&
      (
        typeof usage.estimated_cost_usd !== "number" ||
        !Number.isFinite(usage.estimated_cost_usd) ||
        usage.estimated_cost_usd < 0
      )
    )
  ) {
    throw invalidResponseError();
  }
  if (payload.quota !== null && payload.quota !== undefined) {
    if (Object.hasOwn(payload.quota, "remaining_total")) {
      validateTrialQuota(payload.quota);
    } else {
      validateRegisteredQuota(payload.quota);
    }
  }
  return payload;
}

function validateTrialQuota(value) {
  const quota = expectObject(value);
  if (
    !Number.isInteger(quota.remaining_total) ||
    quota.remaining_total < 0 ||
    quota.remaining_total > 5
  ) {
    throw invalidResponseError();
  }
  return quota;
}

function validateRegisteredQuota(value) {
  const quota = expectObject(value);
  if (!['daily_token_limit', 'used_tokens', 'reserved_tokens', 'remaining_tokens'].every(
    key => Number.isSafeInteger(quota[key]) && quota[key] >= 0
  ) || quota.daily_token_limit < 1 || quota.remaining_tokens !== Math.max(0,
    quota.daily_token_limit - quota.used_tokens - quota.reserved_tokens)) {
    throw invalidResponseError();
  }
  expectString(quota.day_resets_at);
  return quota;
}

function validateCoverage(value) {
  const coverage = expectObject(value);
  if (!COVERAGE_MODES.has(coverage.mode)) {
    throw invalidResponseError();
  }
  assertTopicId(coverage.topic_id);
  expectString(coverage.topic_label);
  expectString(coverage.notice);
  if (
    coverage.confidence !== null &&
    (
      typeof coverage.confidence !== "number" ||
      !Number.isFinite(coverage.confidence) ||
      coverage.confidence < 0 ||
      coverage.confidence > 1
    )
  ) {
    throw invalidResponseError();
  }
  if (coverage.mode === "formal") {
    assertTopicId(coverage.playbook_id);
  } else if (coverage.playbook_id !== null) {
    throw invalidResponseError();
  }
  if (
    !Array.isArray(coverage.risk_flags) ||
    coverage.risk_flags.some((flag) => !RISK_FLAGS.has(flag)) ||
    new Set(coverage.risk_flags).size !== coverage.risk_flags.length ||
    (
      coverage.mode === "emergency_guidance" &&
      coverage.risk_flags.length === 0
    )
  ) {
    throw invalidResponseError();
  }
}

function validateGuidance(value) {
  const guidance = expectObject(value);
  if (
    guidance.direct_answer !== null &&
    (
      typeof guidance.direct_answer !== "string" ||
      guidance.direct_answer.trim().length === 0 ||
      guidance.direct_answer.length > 1200
    )
  ) {
    throw invalidResponseError();
  }
  validateBoundedUniqueStringArray(guidance.evidence_now, 12, 1);
  validateBoundedUniqueStringArray(guidance.actions, 12, 1);
  validateCommunicationGuide(guidance.communication_guide);
  validateBoundedUniqueStringArray(guidance.limitations, 12, 1);
  if (
    guidance.next_question !== null &&
    (
      typeof guidance.next_question !== "string" ||
      guidance.next_question.length === 0
    )
  ) {
    throw invalidResponseError();
  }
}

function validateReply(value) {
  const reply = expectObject(value);
  expectString(reply.text);
  if (reply.text.length > 1200) {
    throw invalidResponseError();
  }
  validateBoundedUniqueStringArray(reply.suggested_actions, 3);
  validateBoundedUniqueStringArray(reply.citation_refs, 20);

  if (reply.new_case !== null) {
    const newCase = expectObject(reply.new_case);
    const scenarioValid =
      newCase.scenario_id === null ||
      (
        typeof newCase.scenario_id === "string" &&
        newCase.scenario_id.length > 0
      );
    const labelValid =
      newCase.label === null ||
      (
        typeof newCase.label === "string" &&
        newCase.label.length > 0
      );
    if (
      !scenarioValid ||
      !labelValid ||
      (newCase.scenario_id === null) !== (newCase.label === null)
    ) {
      throw invalidResponseError();
    }
  }
}

function validateTurnCombination(payload) {
  const hasPlan =
    payload.plan !== null && payload.verdict !== null;
  const hasPartialPlan =
    (payload.plan === null) !== (payload.verdict === null);
  const isGuidanceTurn = [
    "unverified_guidance",
    "emergency_guidance",
  ].includes(payload.turn_kind);
  const isSafeUnverifiedClarification =
    payload.turn_kind === "fact_collection" &&
    payload.coverage !== null &&
    payload.coverage.mode === "unverified_guidance";

  if (hasPartialPlan) {
    throw invalidResponseError();
  }
  if (isGuidanceTurn) {
    if (
      payload.coverage === null ||
      payload.guidance === null ||
      payload.coverage.mode !== payload.turn_kind ||
      hasPlan ||
      payload.reply !== null ||
      payload.questions.length > 0 ||
      payload.citations.some(
        (citation) => citation.basis_scope !== "general",
      ) ||
      !sameStringArray(
        payload.limitations,
        payload.guidance.limitations,
      ) ||
      payload.can_ask_more !==
        (payload.guidance.next_question !== null) ||
      (
        payload.turn_kind === "emergency_guidance" &&
        payload.status !== "escalate"
      )
    ) {
      throw invalidResponseError();
    }
    return;
  }
  if (
    payload.guidance !== null ||
    (
      payload.coverage !== null &&
      payload.coverage.mode !== "formal" &&
      !isSafeUnverifiedClarification
    )
  ) {
    throw invalidResponseError();
  }
  if (
    payload.turn_kind === "fact_collection" &&
    (
      hasPlan ||
      payload.citations.some(
        (citation) => citation.basis_scope !== "general",
      ) ||
      (
        payload.reply !== null &&
        payload.reply.new_case !== null
      ) ||
      (
        payload.questions.length === 0 &&
        payload.limitations.length === 0
      )
    )
  ) {
    throw invalidResponseError();
  }
  if (
    payload.turn_kind === "initial_plan" &&
    (!hasPlan || payload.reply !== null)
  ) {
    throw invalidResponseError();
  }
  if (
    payload.turn_kind === "plan_update" &&
    (
      !hasPlan ||
      (
        payload.reply !== null &&
        payload.reply.new_case !== null
      )
    )
  ) {
    throw invalidResponseError();
  }
  if (
    payload.turn_kind === "followup_answer" &&
    (
      hasPlan ||
      payload.reply === null ||
      payload.reply.new_case !== null
    )
  ) {
    throw invalidResponseError();
  }
  if (
    payload.turn_kind === "new_case" &&
    (
      hasPlan ||
      payload.reply === null ||
      payload.reply.new_case === null
    )
  ) {
    throw invalidResponseError();
  }
  if (payload.reply !== null) {
    const publicRefs = payload.citations.map((citation) => citation.ref);
    const referencesAreInvalid = payload.turn_kind === "plan_update"
      ? payload.reply.citation_refs.some(
        (ref) => !publicRefs.includes(ref),
      )
      : (
      payload.reply.citation_refs.length !== publicRefs.length ||
      payload.reply.citation_refs.some(
        (ref, index) => ref !== publicRefs[index],
      )
      );
    if (referencesAreInvalid) {
      throw invalidResponseError();
    }
  }
}

function validatePlan(value) {
  const plan = expectObject(value);
  expectString(plan.summary);
  validateStringArray(plan.evidence_now);
  validateStringArray(plan.actions);
  expectString(plan.communication_text);
  if (
    plan.communication_guide !== null &&
    plan.communication_guide !== undefined
  ) {
    validateCommunicationGuide(plan.communication_guide);
    if (
      plan.communication_text !== plan.communication_guide.message
    ) {
      throw invalidResponseError();
    }
  }
  validateStringArray(plan.limitations);

  if (plan.time_limit !== null) {
    const timeLimit = expectObject(plan.time_limit);
    expectString(timeLimit.label);
    expectString(timeLimit.status);
    expectString(timeLimit.legal_ref);
    expectString(timeLimit.reminder);
  }

  const jurisdiction = expectObject(plan.jurisdiction);
  expectString(jurisdiction.status);
  validateStringArray(jurisdiction.notices);
}

function validateCommunicationGuide(value) {
  const guide = expectObject(value);
  expectString(guide.recipient);
  validateBoundedUniqueStringArray(guide.channels, 5, 1);
  expectString(guide.when_to_send);
  expectString(guide.objective);
  expectString(guide.message);
  validateBoundedUniqueStringArray(guide.after_sending, 8, 1);
  validateBoundedUniqueStringArray(guide.escalation, 8, 1);
  validateBoundedUniqueStringArray(
    guide.required_before_send,
    8,
  );
}

function validateCitation(value) {
  const citation = expectObject(value);
  for (const field of [
    "ref",
    "law_name",
    "article_no",
    "content",
    "effective_date",
    "source_url",
  ]) {
    expectString(citation[field]);
  }
  let source;
  try {
    source = new URL(citation.source_url);
  } catch {
    throw invalidResponseError();
  }
  if (!["http:", "https:"].includes(source.protocol)) {
    throw invalidResponseError();
  }
  if (!["case_specific", "general"].includes(citation.basis_scope)) {
    throw invalidResponseError();
  }
  if (
    citation.applicability_notice !== null &&
    (
      typeof citation.applicability_notice !== "string" ||
      citation.applicability_notice.trim().length === 0
    )
  ) {
    throw invalidResponseError();
  }
}

function validateAttachmentReview(value) {
  const item = expectObject(value);
  expectExactFields(item, REVIEW_ATTACHMENT_FIELDS);
  validateAttachmentBase(item);
  if (!ATTACHMENT_STATUSES.has(item.status)) {
    throw invalidResponseError();
  }
  validateExtractionBlocks(item.blocks, item.page_count);
  validateWarnings(item.warnings);
  validateNullableString(item.confirmed_text);
  if (
    item.error_code !== null &&
    !ATTACHMENT_ERROR_CODES.has(item.error_code)
  ) {
    throw invalidResponseError();
  }

  const hasExtractionMetadata =
    item.media_type !== null &&
    item.page_count !== null &&
    item.extraction_method !== null;
  const hasExtraction =
    hasExtractionMetadata &&
    item.blocks.length > 0;
  if (
    item.status === "processing" &&
    (
      item.blocks.length > 0 ||
      item.confirmed_text !== null ||
      item.error_code !== null ||
      item.extraction_method !== null
    )
  ) {
    throw invalidResponseError();
  }
  if (
    item.status === "review_required" &&
    (
      !hasExtraction ||
      item.confirmed_text !== null ||
      item.error_code !== null
    )
  ) {
    throw invalidResponseError();
  }
  if (
    ["confirmed", "bound"].includes(item.status) &&
    (
      !hasExtractionMetadata ||
      !isNonBlankString(item.confirmed_text) ||
      item.error_code !== null
    )
  ) {
    throw invalidResponseError();
  }
  if (
    item.status === "failed" &&
    (
      !ATTACHMENT_ERROR_CODES.has(item.error_code) ||
      item.blocks.length > 0 ||
      item.confirmed_text !== null
    )
  ) {
    throw invalidResponseError();
  }
  return item;
}

function validateRequestedAttachment(
  value,
  attachmentId,
  expectedStatus = null,
) {
  const item = validateAttachmentReview(value);
  if (
    item.id.toLowerCase() !== attachmentId.toLowerCase() ||
    (expectedStatus !== null && item.status !== expectedStatus)
  ) {
    throw invalidResponseError();
  }
  return item;
}

function validateAttachmentTurn(value) {
  const item = expectObject(value);
  expectExactFields(item, TURN_ATTACHMENT_FIELDS);
  validateAttachmentBase(item);
  if (
    item.status !== "bound" ||
    item.media_type === null ||
    item.page_count === null ||
    item.extraction_method === null ||
    !isNonBlankString(item.confirmed_text)
  ) {
    throw invalidResponseError();
  }
  validateWarnings(item.warnings);
  return item;
}

function validateAttachmentBase(item) {
  assertUuid(item.id);
  if (
    !isNonBlankString(item.original_name) ||
    item.original_name.length > 255 ||
    /[\u0000-\u001f\u007f-\u009f]/u.test(item.original_name) ||
    !Number.isInteger(item.size_bytes) ||
    item.size_bytes < 0 ||
    (
      item.media_type !== null &&
      !ATTACHMENT_MEDIA_TYPES.has(item.media_type)
    ) ||
    (
      item.page_count !== null &&
      (
        !Number.isInteger(item.page_count) ||
        item.page_count < 1
      )
    ) ||
    (
      item.extraction_method !== null &&
      !EXTRACTION_METHODS.has(item.extraction_method)
    )
  ) {
    throw invalidResponseError();
  }
}

function validateExtractionBlocks(blocks, pageCount) {
  if (!Array.isArray(blocks)) {
    throw invalidResponseError();
  }
  const positions = new Set();
  for (const value of blocks) {
    const block = expectObject(value);
    expectExactFields(block, EXTRACTION_BLOCK_FIELDS);
    if (
      !Number.isInteger(block.page_number) ||
      block.page_number < 1 ||
      !Number.isInteger(block.block_index) ||
      block.block_index < 0 ||
      !isNonBlankString(block.text) ||
      typeof block.confidence !== "number" ||
      !Number.isFinite(block.confidence) ||
      block.confidence < 0 ||
      block.confidence > 1 ||
      (
        pageCount !== null &&
        block.page_number > pageCount
      )
    ) {
      throw invalidResponseError();
    }
    const position = `${block.page_number}:${block.block_index}`;
    if (positions.has(position)) {
      throw invalidResponseError();
    }
    positions.add(position);
  }
}

function validateWarnings(warnings) {
  if (
    !Array.isArray(warnings) ||
    warnings.some(
      (warning) =>
        typeof warning !== "string" ||
        !WARNING_CODE_PATTERN.test(warning),
    ) ||
    new Set(warnings).size !== warnings.length
  ) {
    throw invalidResponseError();
  }
}

function validateAttachmentIds(values) {
  if (
    !Array.isArray(values) ||
    values.length > 3 ||
    new Set(values).size !== values.length
  ) {
    throw invalidRequestError("本轮最多选择 3 个不同附件。");
  }
  try {
    values.forEach(assertUuid);
  } catch {
    throw invalidRequestError("附件状态无效，请重新上传。");
  }
}

function expectExactFields(value, fields) {
  const keys = Object.keys(value);
  if (
    keys.length !== fields.size ||
    keys.some((key) => !fields.has(key))
  ) {
    throw invalidResponseError();
  }
}

function validateNullableString(value) {
  if (value !== null && !isNonBlankString(value)) {
    throw invalidResponseError();
  }
}

function validatePipelineStatus(value) {
  if (!PIPELINE_STATUSES.has(value)) {
    throw invalidResponseError();
  }
}

function validateStringArray(value) {
  if (!Array.isArray(value) || value.some((item) => typeof item !== "string")) {
    throw invalidResponseError();
  }
}

function validateBoundedUniqueStringArray(
  value,
  maximum,
  minimum = 0,
) {
  validateStringArray(value);
  if (
    value.length < minimum ||
    value.length > maximum ||
    value.some((item) => item.trim().length === 0) ||
    new Set(value).size !== value.length
  ) {
    throw invalidResponseError();
  }
}

function expectObject(value) {
  if (!isObject(value)) {
    throw invalidResponseError();
  }
  return value;
}

function expectString(value) {
  if (typeof value !== "string" || value.length === 0) {
    throw invalidResponseError();
  }
  return value;
}

function assertUuid(value) {
  if (typeof value !== "string" || !UUID_PATTERN.test(value)) {
    throw invalidResponseError();
  }
}

function assertTopicId(value) {
  if (
    typeof value !== "string" ||
    !/^[a-z][a-z0-9_]{1,99}$/.test(value)
  ) {
    throw invalidResponseError();
  }
}

function sameStringArray(left, right) {
  return (
    left.length === right.length &&
    left.every((item, index) => item === right[index])
  );
}

function isObject(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function isNonBlankString(value) {
  return typeof value === "string" && value.trim().length > 0;
}

function attachmentErrorMessage(code) {
  const messages = {
    attachment_type_unsupported:
      "仅支持 PDF、PNG、JPG 或 JPEG 文件。",
    attachment_type_mismatch:
      "文件内容与格式不一致，请重新选择原始文件。",
    attachment_name_invalid:
      "文件名无效，请重命名后重新选择。",
    attachment_pdf_encrypted:
      "暂不支持加密 PDF，请移除密码后重试。",
    attachment_corrupt:
      "文件无法读取，请重新导出或选择其他文件。",
    attachment_text_empty:
      "未识别到可核对文字，请选择更清晰的文件。",
    attachment_too_large:
      "文件过大，请压缩或拆分后重试。",
    attachment_page_limit_exceeded:
      "PDF 页数过多，请拆分后重试。",
    attachment_pixel_limit_exceeded:
      "图片尺寸过大，请缩小后重试。",
    attachment_extracted_text_too_long:
      "文件文字过多，请拆分后重试。",
    attachment_extraction_timeout:
      "文件处理超时，请缩小文件或稍后重试。",
    attachment_not_found:
      "附件不存在或已过期，请重新上传。",
    attachment_not_reviewable:
      "当前附件状态不可核对，请刷新后重试。",
    attachment_not_confirmed:
      "附件尚未确认，请先核对文字。",
    attachment_already_bound:
      "附件已用于其他咨询，请重新上传。",
    attachment_count_exceeded:
      "本轮附件数量过多，请移除部分附件。",
    attachment_context_too_long:
      "本轮附件文字总量过多，请减少内容后重试。",
    attachment_service_unavailable:
      "本地文字提取暂时不可用，仍可继续文字咨询。",
  };
  return Object.hasOwn(messages, code) ? messages[code] : null;
}

function invalidRequestError(userMessage) {
  return new ApiError({
    code: "invalid_request",
    status: 0,
    message: "Request shape is invalid",
    userMessage,
  });
}

function invalidResponseError() {
  return new ApiError({
    code: "invalid_response",
    status: 500,
    message: "Response shape is invalid",
    userMessage: "服务返回的数据未通过完整性检查，已停止展示。",
    retryable: true,
  });
}

// Shared by the typed SSE transport; credentials and CSRF stay in one place.
export { safeFetch, responseError, validateConsultResponse, validateSessionSummary, validateSessionFacts, validateSessionActions, validateSessionExport, validateSessionLetter };

function validateCustomProviderConfig(value) {
  const payload = expectObject(value);
  if (typeof payload.enabled !== "boolean") throw invalidResponseError();
  if (!Array.isArray(payload.allowed_hosts)) throw invalidResponseError();
  for (const host of payload.allowed_hosts) {
    expectString(host);
  }
  expectString(payload.default_model);
  expectString(payload.default_base_url);
  expectString(payload.protocol);
  if (!Array.isArray(payload.presets)) throw invalidResponseError();
  for (const preset of payload.presets) {
    const p = expectObject(preset);
    expectString(p.id);
    expectString(p.display_name);
    expectString(p.base_url);
    expectString(p.model);
    if (typeof p.reasoning_enabled !== "boolean") throw invalidResponseError();
  }
  return payload;
}

function validateCustomProviderTestResponse(value) {
  const payload = expectObject(value);
  if (payload.connected !== true || payload.provider !== "custom") {
    throw invalidResponseError();
  }
  expectString(payload.model);
  return payload;
}

export async function getCustomProviderConfig() {
  return requestJson(
    "/api/providers/custom/config",
    {},
    validateCustomProviderConfig,
  );
}

export async function testCustomProvider(profile) {
  if (!isObject(profile)) {
    throw invalidRequestError("请填写模型配置。");
  }
  if (!profile.data_processing_accepted) {
    throw invalidRequestError("请先同意数据处理条款。");
  }
  return requestJson(
    "/api/providers/custom/test",
    {
      method: "POST",
      body: JSON.stringify(profile),
    },
    validateCustomProviderTestResponse,
  );
}

function validateProviderList(value) {
  const payload = expectObject(value);
  if (!Array.isArray(payload.providers) || payload.providers.length === 0) {
    throw invalidResponseError();
  }
  const ids = new Set();
  let defaultCount = 0;
  for (const item of payload.providers) {
    const provider = expectObject(item);
    expectString(provider.id);
    expectString(provider.display_name);
    expectString(provider.model);
    if (
      typeof provider.available !== "boolean" ||
      typeof provider.offline !== "boolean" ||
      typeof provider.is_default !== "boolean"
    ) {
      throw invalidResponseError();
    }
    if (provider.available && provider.unavailable_reason !== null && provider.unavailable_reason !== undefined) {
      throw invalidResponseError();
    }
    if (!provider.available && !isNonBlankString(provider.unavailable_reason)) {
      throw invalidResponseError();
    }
    if (ids.has(provider.id)) {
      throw invalidResponseError();
    }
    ids.add(provider.id);
    if (provider.is_default) {
      defaultCount++;
    }
  }
  if (defaultCount !== 1) {
    throw invalidResponseError();
  }
  return payload;
}

export async function listProviders() {
  return requestJson(
    "/api/providers",
    {},
    validateProviderList,
  );
}

export async function regenerateTurn(sessionId, turnId, payload) {
  assertUuid(sessionId);
  assertUuid(turnId);
  const options = { method: 'POST' };
  if (payload !== undefined && payload !== null) {
    if (payload.custom_provider && payload.provider_id) {
      throw invalidRequestError("平台模型和自有API不能同时选择。");
    }
    options.body = JSON.stringify(payload);
  }
  const result = await requestConsultJson(
    '/api/sessions/' + encodeURIComponent(sessionId) + '/turns/' + encodeURIComponent(turnId) + '/regenerate',
    options,
    REGENERATE_TIMEOUT_MS,
  );
  if (result.session_id !== sessionId || result.turn_id !== turnId) throw invalidResponseError();
  return result;
}
