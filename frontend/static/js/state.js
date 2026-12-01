/**
 * Centralized application state for the 3-screen SPA flow.
 */

export const state = {
  screen: 'search', // 'search' | 'goal' | 'dashboard'
  health: null,
  metadata: null,
  player: null,
  selectedRole: 'MIDDLE',
  analysis: null,
};

export function setPlayer(playerSummary) {
  state.player = playerSummary;
  state.selectedRole = playerSummary.detected_role || 'MIDDLE';
  state.analysis = null;
}

export function setSelectedRole(role) {
  state.selectedRole = role;
}

export function setAnalysis(analysisResponse) {
  state.analysis = analysisResponse;
}

export function setScreen(screenName) {
  state.screen = screenName;
}
