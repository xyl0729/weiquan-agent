import { ref } from 'vue';
import type { ConsultationState } from '@/composables/useConsultation';
import { safeMessage } from './presentation';
type PollState = Pick<ConsultationState, 'attachments' | 'busy' | 'working' | 'refreshAttachment'>;
export function createAttachmentPoller(session: PollState, options: {
  maxAttempts?: number; schedule?: (callback: () => Promise<void>) => ReturnType<typeof setTimeout>;
  cancel?: (id: ReturnType<typeof setTimeout>) => void;
} = {}) {
  const notice = ref(''); const attempts = new Map<string, number>(); let stopped = true; let generation = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const schedule = options.schedule ?? (fn => setTimeout(() => { void fn(); }, 1800));
  const cancel = options.cancel ?? clearTimeout;
  function enqueue(version: number) { if (!stopped && version === generation) timer = schedule(() => tick(version)); }
  async function tick(version: number) {
    if (stopped || version !== generation) return;
    if (session.busy.value || session.working.value) { enqueue(version); return; }
    const files = session.attachments.value.filter(file => file.status === 'processing');
    const next = files.find(file => (attempts.get(file.id) ?? 0) < (options.maxAttempts ?? 20));
    if (!next) { if (files.length) notice.value = '材料仍在处理中，自动核对已暂停。请稍后点击刷新状态，或移除材料。'; return; }
    attempts.set(next.id, (attempts.get(next.id) ?? 0) + 1);
    try { await session.refreshAttachment(next.id); }
    catch (error) { if (version === generation) { notice.value = safeMessage(error, '材料状态读取失败，请手动刷新状态。'); return; } }
    enqueue(version);
  }
  function start() { if (timer !== undefined) cancel(timer); stopped = false; enqueue(++generation); }
  function stop() { stopped = true; generation++; if (timer !== undefined) cancel(timer); timer = undefined; }
  function reset() { stop(); attempts.clear(); notice.value = ''; start(); }
  return { notice, start, stop, reset };
}
export const MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024;

export function attachmentFileError(file: Pick<File, 'name' | 'type' | 'size'>): string {
  const extension = /\.(pdf|png|jpe?g)$/i.test(file.name);
  const mime = !file.type || ['application/pdf', 'image/png', 'image/jpeg'].includes(file.type);
  if (!extension || !mime) return '只支持 PDF、PNG 或 JPEG 材料。';
  if (!file.size) return '文件为空，请重新选择。';
  if (file.size > MAX_ATTACHMENT_BYTES) return '单个文件不能超过 10MB，请压缩或拆分后重新上传。';
  return '';
}
