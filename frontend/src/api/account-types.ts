import type { RegisteredQuota, TrialQuota } from './types';
export interface RuntimeConfig {
  identity_mode: 'local_full_test' | 'account';
  anonymous_trial_enabled?: boolean;
  max_message_length?: number;
  trial_max_message_length?: number;
}
export interface CaptchaConfig { enabled: boolean; scene_id: string; prefix: string; region: 'cn' }
export interface PrivacyPolicy { version: string; text: string }
export interface Account {
  user: { id: string; email: string; role: 'user' | 'admin'; status: 'pending_verification' | 'active' | 'disabled'; verified_at: string | null; created_at: string };
  quota: RegisteredQuota; privacy_version: string; privacy_acceptance_required: boolean;
}
export interface TrialStart { identity_id: string; quota: TrialQuota }
export interface AttachmentReview {
  id: string; status: 'processing' | 'review_required' | 'confirmed' | 'failed' | 'bound';
  original_name: string; media_type: string; size_bytes: number; page_count: number | null;
  extraction_method: string | null;
  blocks: Array<{ page_number: number; block_index: number; text: string; confidence: number | null }>;
  warnings: string[]; confirmed_text: string | null; error_code: string | null;
}
