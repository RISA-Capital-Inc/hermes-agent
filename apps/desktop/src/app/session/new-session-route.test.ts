/** Invariant behind the #8 re-home regression: a generic New Session in a window
 * that was NOT opened via "Open profile in new window" must not pin a bare
 * profile with a null connection. That pin takes the legacy local gateway door
 * (`ensureGatewayProfile(..., { forceLegacyRoute: true })` →
 * `applyActive(primaryProfile)`) and physically moves the window to another
 * Hermes. The captured new-chat route keeps the window's real registry
 * connectionId. One invariant; no snapshots.
 *
 * Live repro (owner's desktop.log, 2026-11-30, window pinned to risa-dev):
 *   [gateway-route win=secondary] active key=conn:risa-dev::default via=secondary conn=risa-dev profile=default
 *   [gateway-route win=secondary] active key=default              via=primary   conn=risa-rene profile=default
 * alternating every 2–5 s — the bare profile key took the legacy local door and
 * the primary answered. See risa-hermes-plugin-session-owner#8. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { $defaultProfileRoute } from '@/store/default-profile'
import {
  $newChatConnectionId,
  $newChatProfile,
  $newChatRoute,
  captureNewChatSource,
  ensureGatewayAgent,
  ensureGatewayProfile,
  pinLegacyNewChatProfile
} from '@/store/profile'
import { $projectScope, ALL_PROJECTS } from '@/store/project-scope'

import { defaultNewSessionTarget, prepareDefaultNewSession } from './new-session-route'

vi.mock('@/store/profile', async original => ({
  ...(await original<Record<string, unknown>>()),
  ensureGatewayAgent: vi.fn(async () => undefined),
  ensureGatewayProfile: vi.fn(async () => undefined),
  pinLegacyNewChatProfile: vi.fn()
}))

beforeEach(() => {
  $projectScope.set(ALL_PROJECTS)
  $defaultProfileRoute.set(null)
  $newChatRoute.set(null)
  $newChatProfile.set(null)
  $newChatConnectionId.set(null)
  captureNewChatSource(null)
  window.history.replaceState(null, '', '/')
})

afterEach(() => {
  window.history.replaceState(null, '', '/')
  $defaultProfileRoute.set(null)
  $newChatRoute.set(null)
  $newChatProfile.set(null)
  $newChatConnectionId.set(null)
  captureNewChatSource(null)
  vi.clearAllMocks()
})

describe('new-session-route re-home invariant (#8)', () => {
  it('a generic New Session on an unpinned seeded window pins nothing and keeps the window connection', () => {
    // The owner's window: a launch seed `profile=risa-dev` (connection empty →
    // legacy local), NO profileWindow flag. The saved app default holds the
    // window's true owner route (the window is on the risa-dev connection).
    window.history.replaceState(null, '', '/?profile=risa-dev&connectionId=')
    const windowOwner = { connectionId: 'conn-risa-dev', profile: 'risa-dev' }
    $defaultProfileRoute.set(windowOwner)

    const target = defaultNewSessionTarget()

    if (!target) {
      throw new Error('expected the saved default route to be the New Session target')
    }

    // Not a null-connection pin: the target route carries the connection.
    expect(target.route).toEqual(windowOwner)

    prepareDefaultNewSession()

    // No window move: neither the legacy pin nor the legacy-door activation fires.
    expect(pinLegacyNewChatProfile).not.toHaveBeenCalled()
    expect(ensureGatewayProfile).not.toHaveBeenCalled()

    // Activation runs on the window's own registry connection, and the captured
    // new-chat state keeps that connectionId everywhere.
    expect(ensureGatewayAgent).toHaveBeenCalledWith('conn-risa-dev', 'risa-dev')
    expect($newChatRoute.get()).toEqual(windowOwner)
    expect($newChatConnectionId.get()).toBe('conn-risa-dev')
    expect($newChatProfile.get()).toBe('risa-dev')

    // Same window, no saved default: the launch seed must NOT become a
    // null-connection pin — nothing fires at all, so nothing can move the window.
    $defaultProfileRoute.set(null)
    vi.clearAllMocks()

    expect(defaultNewSessionTarget()).toBeNull()
    prepareDefaultNewSession()
    expect(pinLegacyNewChatProfile).not.toHaveBeenCalled()
    expect(ensureGatewayProfile).not.toHaveBeenCalled()
    expect(ensureGatewayAgent).not.toHaveBeenCalled()
  })
})
