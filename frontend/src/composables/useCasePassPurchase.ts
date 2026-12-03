import { computed, onScopeDispose, ref, watch } from 'vue';
import {
  createCasePassOrder,
  fetchCasePassOrder,
  isMaterialSnapshotFingerprint,
  type CasePassOffer,
  type CasePassOrderCheckout,
  type PaymentChannel,
} from '@/api/battle-pack';
import type { ConsultationState } from '@/composables/useConsultation';
import { createQrSvg, type QrSvg } from '@/utils/qrSvg';

const POLL_MS = 3000;
const MAX_POLLS = 60;
const REQUEST_TIMEOUT_MS = 15000;
const EXPIRED = '支付码已失效，请重新生成。已支付可手动刷新状态。';
const POLL_LIMIT = '自动查询已超时，请手动刷新状态或重新生成支付码。';

interface Options {
  session: Pick<ConsultationState, 'sessionId' | 'identity' | 'account'>;
  generation: () => number;
  offer: () => CasePassOffer | null;
  fingerprint: () => string | undefined;
  onUnlocked: () => void;
}

interface Attempt {
  channel: PaymentChannel;
  key: string;
  fingerprint?: string;
  expiresAt?: number;
  stopped?: string;
}

export function useCasePassPurchase({ session, generation, offer, fingerprint, onUnlocked }: Options) {
  const opened = ref(false);
  const channel = ref<PaymentChannel | null>(null);
  const order = ref<CasePassOrderCheckout | null>(null);
  const qr = ref<QrSvg | null>(null);
  const submitting = ref(false);
  const checking = ref(false);
  const canRegenerate = ref(false);
  const notice = ref('');
  const channels = computed(() => offer()?.enabled_payment_channels ?? []);
  const canSubmit = computed(() => channel.value !== null && channels.value.includes(channel.value) &&
    !submitting.value && !checking.value && (order.value === null || canRegenerate.value));

  let attempt: Attempt | null = null;
  let controller: AbortController | null = null;
  let pollTimer: ReturnType<typeof setTimeout> | undefined;
  let expiryTimer: ReturnType<typeof setTimeout> | undefined;
  let requestTimer: ReturnType<typeof setTimeout> | undefined;
  let pollCount = 0;

  const context = [
    () => session.sessionId.value,
    () => session.identity.value,
    () => session.account.value?.user?.id,
    generation,
  ] as const;

  function beginRequest(onTimeout: () => void) {
    const originalContext = context.map(read => read());
    const request = new AbortController();
    controller = request;
    requestTimer = setTimeout(() => {
      finishRequest(request);
      request.abort();
      onTimeout();
    }, REQUEST_TIMEOUT_MS);
    return {
      request,
      current: () => controller === request && !request.signal.aborted && opened.value &&
        context.every((read, index) => Object.is(read(), originalContext[index])),
    };
  }

  function finishRequest(request: AbortController) {
    if (controller !== request) return;
    controller = null;
    clearTimeout(requestTimer);
    requestTimer = undefined;
    submitting.value = false;
    checking.value = false;
  }

  function clearTimers() {
    clearTimeout(pollTimer);
    clearTimeout(expiryTimer);
    pollTimer = expiryTimer = undefined;
    if (controller) {
      const request = controller;
      finishRequest(request);
      request.abort();
    }
  }

  function clearOrder() {
    clearTimers();
    order.value = null;
    qr.value = null;
    canRegenerate.value = false;
    notice.value = '';
    pollCount = 0;
  }

  function close() {
    opened.value = false;
    clearOrder();
    channel.value = null;
  }

  function reset() {
    close();
    attempt = null;
  }

  function unlock() {
    reset();
    onUnlocked();
  }

  function chooseChannel(next: PaymentChannel) {
    if (!opened.value || !channels.value.includes(next) || next === channel.value) return;
    const hadPendingOrder = order.value !== null && !canRegenerate.value;
    clearOrder();
    if (attempt?.channel !== next) attempt = null;
    channel.value = next;
    if (attempt?.expiresAt !== undefined && Date.now() >= attempt.expiresAt) attempt.stopped = EXPIRED;
    if (attempt?.stopped) {
      canRegenerate.value = true;
      notice.value = '支付码已失效或超时，请重新生成。';
    } else if (hadPendingOrder) {
      notice.value = '已切换支付渠道。若已在原渠道扫码付款，请勿重复支付。';
    }
  }

  function open() {
    if (opened.value || !session.sessionId.value ||
        !['account', 'local'].includes(session.identity.value)) return;
    opened.value = true;
    const initial = channels.value.find(value => value === attempt?.channel) ?? channels.value[0];
    if (initial) chooseChannel(initial);
  }

  function stopPolling(message: string) {
    clearTimers();
    if (attempt) attempt.stopped = message;
    qr.value = null;
    canRegenerate.value = true;
    notice.value = message;
  }

  function schedulePoll() {
    if (attempt?.stopped) return;
    if (pollCount >= MAX_POLLS) {
      stopPolling(POLL_LIMIT);
      return;
    }
    pollTimer = setTimeout(() => {
      pollTimer = undefined;
      if (attempt?.expiresAt !== undefined && Date.now() >= attempt.expiresAt) {
        stopPolling(EXPIRED);
        return;
      }
      pollCount++;
      void refresh();
    }, POLL_MS);
  }

  async function refresh() {
    const sid = session.sessionId.value;
    const active = order.value;
    if (!opened.value || !sid || !active || controller) return;
    clearTimeout(pollTimer);
    pollTimer = undefined;
    checking.value = true;
    const { request, current } = beginRequest(() => {
      notice.value = '查询支付状态超时，请手动刷新状态。';
      schedulePoll();
    });
    try {
      const status = await fetchCasePassOrder(sid, active.order_id, { signal: request.signal });
      if (!current() || order.value?.order_id !== active.order_id) return;
      if (status.status === 'paid' || status.has_pro_pass) {
        unlock();
        return;
      }
      if (status.status !== 'pending') {
        stopPolling('订单已结束，支付码已失效，请重新生成。');
        return;
      }
      notice.value = attempt?.stopped ?? '订单等待支付，可在支付后立即刷新状态。';
    } catch (err) {
      if (!current()) return;
      const error = err as { status?: number; userMessage?: string };
      notice.value = error.userMessage || '查询支付状态失败，请手动刷新状态。';
      if ([401, 403, 404, 422].includes(error.status ?? 0)) {
        stopPolling(notice.value);
        return;
      }
    } finally {
      if (current()) {
        finishRequest(request);
        schedulePoll();
      }
    }
  }

  async function submit() {
    const sid = session.sessionId.value;
    const selected = channel.value;
    if (!opened.value || !sid || !selected || !canSubmit.value) return;
    const renew = canRegenerate.value;
    clearOrder();
    submitting.value = true;
    if (!attempt || renew) {
      const snapshot = fingerprint();
      attempt = {
        channel: selected,
        key: Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join(''),
        fingerprint: isMaterialSnapshotFingerprint(snapshot) ? snapshot : undefined,
      };
    }
    const active = attempt;
    const { request, current } = beginRequest(() => {
      notice.value = '获取支付码超时，请重试。';
    });
    try {
      const checkout = await createCasePassOrder(sid, {
        channel: selected, idempotencyKey: active.key, materialSnapshotFingerprint: active.fingerprint,
        signal: request.signal,
      });
      if (!current()) return;
      const lifetimeMs = Math.min(checkout.expires_in_seconds * 1000, 2_147_483_647);
      active.expiresAt ??= Date.now() + lifetimeMs;
      order.value = checkout;
      if (checkout.status === 'paid') {
        unlock();
      } else if (checkout.status !== 'pending' || active.expiresAt <= Date.now()) {
        stopPolling(EXPIRED);
      } else {
        qr.value = createQrSvg(checkout.code_url);
        expiryTimer = setTimeout(() => stopPolling(EXPIRED), active.expiresAt - Date.now());
        schedulePoll();
      }
    } catch (err) {
      if (!current()) return;
      const error = err as { status?: number; code?: string; userMessage?: string };
      if (error.status === 409 && error.code === 'case_entitlement_already_active') {
        unlock();
      } else if (error.status === 409 && error.code === 'billing_order_conflict') {
        attempt = null;
        canRegenerate.value = true;
        notice.value = '原订单状态已变化，请重新生成支付码。';
      } else {
        notice.value = error.userMessage || '获取支付码失败，请稍后重试。';
      }
    } finally {
      finishRequest(request);
    }
  }

  watch(context, reset, { flush: 'sync' });
  watch(channels, available => {
    if (!opened.value || (channel.value && available.includes(channel.value))) return;
    clearOrder();
    channel.value = null;
    if (available[0]) chooseChannel(available[0]);
  }, { flush: 'sync' });
  onScopeDispose(reset);

  return { opened, channel, channels, order, qr, submitting, checking, canSubmit, canRegenerate, notice,
    open, close, chooseChannel, submit, refresh };
}
