import { computed, ref } from 'vue';
import * as network from '@/api/client';
import type { Account, AttachmentReview, PrivacyPolicy } from '@/api/account-types';
import type { ConsultPreviewEvent, ConsultResponse, CustomProviderRequest, ListSessionsOptions, Quota, SessionSummary, SessionTurn, StageEvent } from '@/api/types';

type Identity = 'guest' | 'trial' | 'account' | 'local';
export type ConsultationClient = Pick<typeof network,
  'getRuntimeConfig' | 'getPrivacyPolicy' | 'getCurrentAccount' | 'refreshCsrfToken' | 'clearCsrfToken' |
  'listSessions' | 'getSession' | 'deleteSession' | 'consultStream' | 'startTrial' |
  'loginAccount' | 'logoutAccount' | 'acceptPrivacy' | 'uploadAttachment' | 'getAttachment' |
  'confirmAttachment' | 'deleteAttachment' | 'regenerateTurn'>;

function failure(message: string): Error {
  return new Error(message);
}

function preflightFailure(message: string): Error {
  return new network.ApiError({
    code: 'request_validation',
    message,
    userMessage: message,
  });
}

function status(error: unknown): number {
  return typeof error === 'object' && error !== null && 'status' in error ? Number(error.status) : 0;
}

/** In-memory only. No preview fixtures or browser-persistent identity/conversation data. */
export function createConsultation(client: ConsultationClient = network) {
  const identity = ref<Identity>('guest');
  const initialized = ref(false);
  const anonymousTrialEnabled = ref(false);
  const inputLimits = ref({ account: 4000, trial: 3000 });
  const maxMessageLength = computed(() => (identity.value === 'trial' ? inputLimits.value.trial : inputLimits.value.account));
  const account = ref<Account | null>(null);
  const privacy = ref<PrivacyPolicy | null>(null);
  const quota = ref<Quota | null>(null);
  const sessions = ref<SessionSummary[]>([]);
  const sessionId = ref<string | null>(null);
  const turns = ref<SessionTurn[]>([]);
  const attachments = ref<AttachmentReview[]>([]);
  const draft = ref('');
  const busy = ref(false);
  const working = ref(false);
  const stage = ref<StageEvent | null>(null);
  const preview = ref<ConsultPreviewEvent | null>(null);
  const freshTurnId = ref<string | null>(null);
  const historyError = ref<unknown>(null);
  const historyRequestVersion = ref(0);
  const sessionExpired = ref(false);
  let context = 0;
  let selection = 0;
  let disposed = false;
  let historyOptionsProvider: (() => ListSessionsOptions | undefined) | null = null;
  let activeSendController: AbortController | null = null;

  const canUseHistory = computed(() => identity.value === 'local' || identity.value === 'account');
  const canSelectModel = computed(() => identity.value === 'local' || identity.value === 'account');
  const latestPlan = computed(() => [...turns.value].reverse().find(turn => turn.response.plan || turn.response.verdict)?.response ?? null);
  const latestResponse = computed(() => turns.value.at(-1)?.response ?? null);

  const ensureIdle = () => {
    if (busy.value || working.value) {
      throw failure('正在处理本次咨询，请等待结果后再操作。');
    }
  };

  function setHistoryOptionsProvider(provider: (() => ListSessionsOptions | undefined) | null) {
    historyOptionsProvider = provider;
  }

  function exclusive<Args extends unknown[], Result>(action: (...args: Args) => Promise<Result>) {
    return async (...args: Args): Promise<Result> => {
      ensureIdle();
      working.value = true;
      try {
        return await action(...args);
      } finally {
        working.value = false;
      }
    };
  }

  function clearConversation() {
    selection++;
    sessionId.value = null;
    turns.value = [];
    attachments.value = [];
    draft.value = '';
    stage.value = null;
    preview.value = null;
    freshTurnId.value = null;
  }

  function markTurnRevealed(turnId?: string | null) {
    if (!turnId || freshTurnId.value === turnId) {
      freshTurnId.value = null;
    }
  }

  function cancelSend(): boolean {
    if (!activeSendController || !busy.value) return false;
    activeSendController.abort();
    activeSendController = null;
    preview.value = null;
    return true;
  }

  function dispose(): void {
    if (disposed) return;
    disposed = true;
    context++;
    selection++;
    historyRequestVersion.value++;
    if (activeSendController) {
      activeSendController.abort();
      activeSendController = null;
    }
  }

  function resetIdentity() {
    context++;
    selection++;
    if (activeSendController) {
      activeSendController.abort();
      activeSendController = null;
    }
    client.clearCsrfToken();
    identity.value = 'guest';
    account.value = null;
    quota.value = null;
    sessions.value = [];
    sessionExpired.value = false;
    clearConversation();
  }

  function expireAccountSession() {
    context++;
    selection++;
    client.clearCsrfToken();
    identity.value = 'guest';
    account.value = null;
    quota.value = null;
    sessions.value = [];
    sessionExpired.value = true;
    // Preserve draft.value so users do not lose unsaved text when re-logging in.
  }

  async function refreshHistory(options?: ListSessionsOptions) {
    if (disposed) return;
    if (!canUseHistory.value) {
      sessions.value = [];
      return;
    }
    const version = context;
    const historyVersion = ++historyRequestVersion.value;
    try {
      const opts = options !== undefined ? options : (historyOptionsProvider ? historyOptionsProvider() : undefined);
      const response = opts ? await client.listSessions(opts) : await client.listSessions();
      if (!disposed && version === context && historyVersion === historyRequestVersion.value) {
        sessions.value = response.sessions;
        historyError.value = null;
      }
    } catch (error) {
      if (!disposed && version === context && historyVersion === historyRequestVersion.value) {
        if (identity.value === 'account' && status(error) === 401) {
          expireAccountSession();
          return;
        }
        historyError.value = error;
      }
    }
  }

  async function initialize() {
    initialized.value = false;
    sessionExpired.value = false;
    const runtime = await client.getRuntimeConfig();
    anonymousTrialEnabled.value =
      runtime.anonymous_trial_enabled !== undefined
        ? runtime.anonymous_trial_enabled
        : true;
    inputLimits.value = {
      account: runtime.max_message_length ?? 4000,
      trial: runtime.trial_max_message_length ?? 3000,
    };
    privacy.value = await client.getPrivacyPolicy();
    if (runtime.identity_mode === 'local_full_test') {
      identity.value = 'local';
    } else {
      try {
        const projection = await client.getCurrentAccount();
        await client.refreshCsrfToken();
        account.value = projection;
        quota.value = projection.quota;
        identity.value = 'account';
      } catch (error) {
        if (status(error) !== 401) throw error;
        identity.value = 'guest';
      }
    }
    initialized.value = true;
    await refreshHistory();
  }

  async function refreshQuota(): Promise<'ok' | 'expired' | 'error' | 'skipped'> {
    if (disposed || identity.value !== 'account') return 'skipped';
    const version = context;
    try {
      const projection = await client.getCurrentAccount();
      if (!disposed && version === context) {
        account.value = projection;
        quota.value = projection.quota;
      }
      return disposed || version !== context ? 'skipped' : 'ok';
    } catch (error) {
      if (!disposed && version === context) {
        if (status(error) === 401) {
          expireAccountSession();
          return 'expired';
        }
        quota.value = null;
      }
      return disposed || version !== context ? 'skipped' : 'error';
    }
  }

  async function beginTrial(accepted: boolean, captchaToken: string | null = null) {
    if (!anonymousTrialEnabled.value) {
      throw preflightFailure('当前仅限受邀/已注册账户登录使用，暂未开放匿名试用。');
    }
    if (!accepted || !privacy.value) throw failure('请先阅读并同意隐私政策。');
    if (identity.value !== 'guest' && identity.value !== 'trial') throw failure('当前身份无需领取试用。');
    const result = await client.startTrial({
      privacyVersion: privacy.value.version,
      privacyAccepted: true,
      captchaToken,
    });
    sessionExpired.value = false;
    identity.value = 'trial';
    quota.value = result.quota;
  }

  async function login(email: string, password: string) {
    const projection = await client.loginAccount({ email, password });
    const shouldPreserveDraft = identity.value === 'guest' || identity.value === 'trial';
    const preservedDraft = shouldPreserveDraft ? draft.value : '';
    context++;
    sessions.value = [];
    clearConversation();
    draft.value = preservedDraft;
    sessionExpired.value = false;
    account.value = projection;
    quota.value = projection.quota;
    identity.value = 'account';
    await refreshHistory();
  }

  async function logout() {
    try {
      await client.logoutAccount();
    } finally {
      resetIdentity();
    }
  }

  async function acceptPolicy() {
    if (!privacy.value || identity.value !== 'account') throw failure('请先登录并加载隐私政策。');
    const policy = await client.acceptPrivacy(privacy.value.version);
    privacy.value = policy;
    if (account.value) {
      account.value = {
        ...account.value,
        privacy_acceptance_required: false,
        privacy_version: policy.version,
      };
    }
  }

  function newCase() {
    ensureIdle();
    clearConversation();
  }

  async function openSession(id: string) {
    if (!canUseHistory.value) throw failure('登录后才能查看历史记录。');
    const request = ++selection;
    const version = context;
    const detail = await client.getSession(id);
    if (disposed || request !== selection || version !== context) return;
    sessionId.value = detail.session.session_id;
    turns.value = detail.turns;
    attachments.value = [];
    draft.value = '';
    preview.value = null;
    freshTurnId.value = null;
  }

  async function deleteSession(id: string) {
    if (!canUseHistory.value) throw failure('登录后才能删除记录。');
    await client.deleteSession(id);
    if (sessionId.value === id) clearConversation();
    await refreshHistory();
  }

  async function send(
    message = draft.value,
    options: {
      custom_provider?: CustomProviderRequest | null;
      provider_id?: string | null;
    } = {}
  ): Promise<ConsultResponse> {
    ensureIdle();
    if (options.custom_provider && options.provider_id) {
      throw preflightFailure('平台模型和自有API不能同时选择。');
    }
    if (!initialized.value || identity.value === 'guest') {
      throw preflightFailure(
        anonymousTrialEnabled.value
          ? '请先登录，或同意隐私政策后开始试用。'
          : '当前仅限受邀/已注册账户登录使用，请先登录账户。'
      );
    }
    if (account.value?.privacy_acceptance_required) {
      throw preflightFailure('请先确认当前隐私政策。');
    }
    if (Array.from(message.trim()).length > maxMessageLength.value) {
      throw preflightFailure(`本轮咨询最多 ${maxMessageLength.value} 字，请精简后再发送。`);
    }
    const text = message.trim();
    if (!text) throw preflightFailure('请填写咨询内容。');
    if (identity.value === 'trial' && attachments.value.length) {
      throw preflightFailure('试用模式不支持附件，请登录。');
    }
    if (attachments.value.some(item => item.status !== 'confirmed')) {
      throw preflightFailure('请先逐项核对并确认附件文字，或移除未确认材料。');
    }
    draft.value = text;
    busy.value = true;
    stage.value = { step: 'understand', index: 0, label: '理解你的描述' };
    preview.value = null;
    freshTurnId.value = null;
    const sentAttachments = [...attachments.value];
    const version = context;
    const controller = new AbortController();
    activeSendController = controller;
    try {
      const isTrial = identity.value === 'trial';
      const result = await client.consultStream(
        {
          message: text,
          ...(sessionId.value ? { session_id: sessionId.value } : {}),
          ...(isTrial ? {} : { attachment_ids: sentAttachments.map(item => item.id) }),
          ...(!isTrial && options.custom_provider ? { custom_provider: options.custom_provider } : {}),
          ...(!isTrial && options.provider_id ? { provider_id: options.provider_id } : {}),
        },
        {
          trial: isTrial,
          signal: controller.signal,
          onStage: value => {
            if (!disposed && version === context && !controller.signal.aborted) stage.value = value;
          },
          onPreview: value => {
            if (!disposed && version === context && !controller.signal.aborted) preview.value = value;
          },
        }
      );
      if (disposed || version !== context) throw failure('账户状态已改变，请重新查看记录。');
      sessionId.value = result.session_id;
      preview.value = null;
      freshTurnId.value = result.turn_id;
      turns.value = [
        ...turns.value,
        {
          turn_id: result.turn_id,
          user_message: text,
          response: result,
          created_at: new Date().toISOString(),
        },
      ];
      quota.value = result.quota ?? quota.value;
      const boundIds = new Set((result.attachments || []).map(item => item.id));
      const unboundAttachments = sentAttachments.filter(item => !boundIds.has(item.id));
      if (unboundAttachments.length > 0) {
        draft.value = text;
        attachments.value = unboundAttachments;
      } else {
        draft.value = '';
        attachments.value = [];
      }
      await refreshHistory();
      return result;
    } catch (error) {
      if (!disposed && version === context) {
        if (identity.value === 'account' && status(error) === 401) {
          expireAccountSession();
        } else if (identity.value === 'trial' && status(error) === 401) {
          identity.value = 'guest';
          quota.value = null;
        } else {
          await refreshQuota();
        }
      }
      throw error;
    } finally {
      if (activeSendController === controller) {
        activeSendController = null;
      }
      if (!disposed) {
        busy.value = false;
        stage.value = null;
        preview.value = null;
      }
    }
  }

  async function regenerateLatest(options: {
    custom_provider?: CustomProviderRequest | null;
    provider_id?: string | null;
  } = {}) {
    if (!canUseHistory.value) throw failure('试用模式暂不支持重新生成，请登录后使用。');
    const latest = turns.value.at(-1);
    const id = sessionId.value;
    if (!id || !latest?.response.degraded) throw failure('只有最新一轮的降级答复可以重新生成。');
    if (options.custom_provider && options.provider_id) {
      throw failure('平台模型和自有API不能同时选择。');
    }
    const payload: { custom_provider?: CustomProviderRequest | null; provider_id?: string | null } = {};
    if (options.custom_provider) payload.custom_provider = options.custom_provider;
    if (options.provider_id) payload.provider_id = options.provider_id;
    const version = context;
    const result = await client.regenerateTurn(
      id,
      latest.turn_id,
      Object.keys(payload).length > 0 ? payload : undefined
    ).catch(async error => {
      if (!disposed && version === context) {
        if (identity.value === 'account' && status(error) === 401) {
          expireAccountSession();
        } else {
          await refreshQuota();
        }
      }
      throw error;
    });
    if (disposed || version !== context || sessionId.value !== id) {
      throw failure('账户或会话状态已改变，请重新查看记录。');
    }
    if (result.session_id !== id || result.turn_id !== latest.turn_id) {
      throw failure('答复记录不一致，请刷新历史记录。');
    }
    turns.value = turns.value.map(turn =>
      turn.turn_id === latest.turn_id
        ? {
            ...turn,
            response: result,
          }
        : turn
    );
    quota.value = result.quota ?? quota.value;
    await refreshHistory();
    return result;
  }

  async function upload(file: File) {
    if (!canUseHistory.value) throw failure('请登录后上传附件。');
    if (attachments.value.length >= 3) throw failure('每轮最多上传 3 份材料。');
    const result = await client.uploadAttachment(file);
    attachments.value = [...attachments.value, result];
    return result;
  }

  async function refreshAttachment(id: string) {
    const result = await client.getAttachment(id);
    attachments.value = attachments.value.map(item => (item.id === id ? result : item));
    return result;
  }

  async function confirmAttachment(id: string, text: string) {
    const result = await client.confirmAttachment(id, text);
    attachments.value = attachments.value.map(item => (item.id === id ? result : item));
    return result;
  }

  async function removeAttachment(id: string) {
    await client.deleteAttachment(id);
    attachments.value = attachments.value.filter(item => item.id !== id);
  }

  return {
    identity,
    initialized,
    anonymousTrialEnabled,
    canSelectModel,
    maxMessageLength,
    account,
    privacy,
    quota,
    sessions,
    sessionId,
    turns,
    attachments,
    draft,
    busy,
    working,
    stage,
    preview,
    freshTurnId,
    historyError,
    historyRequestVersion,
    sessionExpired,
    canUseHistory,
    latestPlan,
    latestResponse,
    setHistoryOptionsProvider,
    markTurnRevealed,
    refreshHistory,
    refreshQuota,
    newCase,
    send,
    cancelSend,
    dispose,
    regenerateLatest: exclusive(regenerateLatest),
    initialize: exclusive(initialize),
    beginTrial: exclusive(beginTrial),
    login: exclusive(login),
    logout: exclusive(logout),
    acceptPolicy: exclusive(acceptPolicy),
    openSession: exclusive(openSession),
    deleteSession: exclusive(deleteSession),
    upload: exclusive(upload),
    refreshAttachment: exclusive(refreshAttachment),
    confirmAttachment: exclusive(confirmAttachment),
    removeAttachment: exclusive(removeAttachment),
  };
}

export type ConsultationState = ReturnType<typeof createConsultation>;
