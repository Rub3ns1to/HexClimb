/**
 * Centralized application state for the 3-screen SPA flow.
 */

export const state = {
  screen: 'search', // 'search' | 'goal' | 'dashboard' | 'duo-goal' | 'duo-dashboard'
  mode: 'solo', // 'solo' | 'duo'
  health: null,
  metadata: null,
  player: null,
  selectedRole: 'MIDDLE',
  analysis: null,
  duoSummary: null,
  duoRoleA: 'MIDDLE',
  duoRoleB: 'JUNGLE',
  duoAnalysis: null,
};

export function setMode(mode) {
  state.mode = mode === 'duo' ? 'duo' : 'solo';
}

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

export function setDuoSummary(duoSummary) {
  state.duoSummary = duoSummary;
  state.duoRoleA = (duoSummary.player_a && duoSummary.player_a.detected_role) || 'MIDDLE';
  state.duoRoleB = (duoSummary.player_b && duoSummary.player_b.detected_role) || 'JUNGLE';
  state.duoAnalysis = null;
}

export function setDuoRoleA(role) {
  state.duoRoleA = role;
}

export function setDuoRoleB(role) {
  state.duoRoleB = role;
}

export function setDuoAnalysis(duoAnalysisResponse) {
  state.duoAnalysis = duoAnalysisResponse;
}

export function setScreen(screenName) {
  state.screen = screenName;
}
