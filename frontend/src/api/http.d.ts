import type {
  ConsultResponse,
  SessionDetail,
  SessionSummary,
  CustomProviderConfigResponse,
  CustomProviderRequest,
  CustomProviderTestResponse,
  ProviderListResponse,
  ListSessionsOptions,
  UpdateSessionMetadataRequest,
  SessionFactsResponse,
  UpdateFactsRequest,
  SessionActionsResponse,
  UpdateActionRequest,
  SessionExportResponse,
  LetterResponse,
  SaveLetterRequest,
} from './types';
import type { RuntimeConfig, CaptchaConfig, PrivacyPolicy, Account, TrialStart, AttachmentReview } from './account-types';
export const SAFE_VALIDATION_CODES: Set<string>;
export class ApiError extends Error {
  code: string; status: number; retryable: boolean; userMessage: string;
  readonly isValidationRejection: boolean;
  constructor(options: { code: string; message: string; userMessage: string; status?: number; retryable?: boolean });
}
export function getHealth(): Promise<unknown>;
export function getRuntimeConfig(): Promise<RuntimeConfig>;
export function getCaptchaConfig(): Promise<CaptchaConfig>;
export function getPrivacyPolicy(): Promise<PrivacyPolicy>;
export function acceptPrivacy(version: string): Promise<PrivacyPolicy>;
export function getCurrentAccount(): Promise<Account>;
export function loginAccount(input: { email: string; password: string }): Promise<Account>;
export function registerAccount(input: { email: string; password: string; captchaToken?: string | null; privacyVersion: string; privacyAccepted: boolean }): Promise<{status: 'accepted'}>;
export function resendVerification(email: string): Promise<{status: 'accepted'}>;
export function verifyEmail(input: {email: string; code: string}): Promise<Account>;
export function refreshCsrfToken(): Promise<string>;
export function clearCsrfToken(): void;
export function logoutAccount(): Promise<void>;
export function requestPasswordReset(email: string): Promise<{status: 'accepted'}>;
export function resetPassword(input: {token: string; newPassword: string}): Promise<void>;
export function startTrial(input?: {captchaToken?: string | null; privacyVersion?: string; privacyAccepted?: boolean}): Promise<TrialStart>;
export function listSessions(options?: ListSessionsOptions): Promise<{sessions: SessionSummary[]}>;
export function getSession(id: string): Promise<SessionDetail>;
export function updateSessionMetadata(sessionId: string, updates: UpdateSessionMetadataRequest): Promise<SessionSummary>;
export function deleteSession(id: string): Promise<void>;
export function getSessionFacts(sessionId: string): Promise<SessionFactsResponse>;
export function updateSessionFacts(sessionId: string, payload: UpdateFactsRequest): Promise<SessionDetail>;
export function getSessionActions(sessionId: string): Promise<SessionActionsResponse>;
export function updateSessionAction(sessionId: string, payload: UpdateActionRequest): Promise<SessionActionsResponse>;
export function getSessionExport(sessionId: string): Promise<SessionExportResponse>;
export function getSessionLetter(sessionId: string, planTurnId?: string | null): Promise<LetterResponse>;
export function saveSessionLetter(sessionId: string, payload: SaveLetterRequest): Promise<LetterResponse>;
export function uploadAttachment(file: File): Promise<AttachmentReview>;
export function getAttachment(id: string): Promise<AttachmentReview>;
export function confirmAttachment(id: string, confirmedText: string): Promise<AttachmentReview>;
export function deleteAttachment(id: string): Promise<void>;
export function listProviders(): Promise<ProviderListResponse>;
export function consult(input: {
  message: string;
  sessionId?: string | null;
  attachmentIds?: string[];
  customProvider?: CustomProviderRequest | null;
  custom_provider?: CustomProviderRequest | null;
  providerId?: string | null;
  provider_id?: string | null;
}): Promise<ConsultResponse>;
export function trialConsult(input: {
  message: string;
  sessionId?: string | null;
  jurisdiction?: string | null;
  providerId?: string | null;
  provider_id?: string | null;
}): Promise<ConsultResponse>;
export function safeFetch(path: string, options: RequestInit): Promise<Response>;
export function responseError(response: Response): Promise<ApiError>;
export function validateConsultResponse(value: unknown): ConsultResponse;
export function validateSessionSummary(value: unknown): SessionSummary;
export function validateSessionFacts(value: unknown): SessionFactsResponse;
export function validateSessionActions(value: unknown): SessionActionsResponse;
export function validateSessionExport(value: unknown): SessionExportResponse;
export function validateSessionLetter(value: unknown): LetterResponse;

export function getCustomProviderConfig(): Promise<CustomProviderConfigResponse>;
export function testCustomProvider(profile: CustomProviderRequest): Promise<CustomProviderTestResponse>;
export function regenerateTurn(
  sessionId: string,
  turnId: string,
  payload?: {
    custom_provider?: CustomProviderRequest | null;
    provider_id?: string | null;
  }
): Promise<ConsultResponse>;
