/**
 * Resolves the effective platform provider ID to be passed to ToolsWorkspace.
 *
 * When custom API mode is active (`isCustomActive === true`), the platform provider
 * selection is isolated and returns `null`. This prevents offline/fake platform
 * selections from erroneously blocking real custom API tool operations (such as
 * MaterialCrosscheckTool and PracticalSkillTool which check `isFakeModel`).
 *
 * In platform mode (`isCustomActive === false`), the original platform selected provider ID
 * is preserved.
 *
 * @param isCustomActive - Whether custom model mode is currently active
 * @param platformSelectedProviderId - The selected provider ID configured in platform models
 * @returns The effective provider ID (`null` when custom active, otherwise the platform value)
 */
export function resolveEffectiveToolProviderId(
  isCustomActive: boolean,
  platformSelectedProviderId: string | null | undefined
): string | null {
  if (isCustomActive) {
    return null;
  }
  return platformSelectedProviderId ?? null;
}

/**
 * Determines whether a provider ID represents an offline/fake provider.
 */
export function isFakeProvider(providerId: string | null | undefined): boolean {
  return providerId === 'fake';
}

/**
 * Evaluates whether tool execution is blocked due to fake model isolation.
 * When custom model is active, platform fake configuration does NOT block tools.
 */
export function isToolFakeBlocked(
  isCustomActive: boolean,
  platformSelectedProviderId: string | null | undefined
): boolean {
  const effectiveId = resolveEffectiveToolProviderId(
    isCustomActive,
    platformSelectedProviderId
  );
  return isFakeProvider(effectiveId);
}
