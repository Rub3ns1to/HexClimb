/**
 * Main entrypoint wiring user interactions across the 3 SPA screens.
 */

import {
  ApiError,
  analyzeDuo,
  analyzeGoal,
  fetchDemoDuo,
  fetchDemoPlayer,
  fetchHealth,
  fetchMetadata,
  lookupDuo,
  lookupPlayer,
} from './api.js';
import { destroyCharts } from './charts.js';
import {
  setAnalysis,
  setDuoAnalysis,
  setDuoRoleA,
  setDuoRoleB,
  setDuoSummary,
  setMode,
  setPlayer,
  setScreen,
  setSelectedRole,
  state,
} from './state.js';
import {
  clearAlert,
  populateRegionsSelect,
  renderDashboard,
  renderDuoDashboard,
  renderDuoGoalScreen,
  renderDuoRoles,
  renderGoalScreen,
  renderRoleButtons,
  setLoading,
  setSearchMode,
  showAlert,
  showScreen,
  updateSystemStatus,
} from './ui.js';

function navigateTo(screenName) {
  setScreen(screenName);
  showScreen(screenName);
}

function handleRoleChange(newRole) {
  setSelectedRole(newRole);
  if (state.player) {
    renderRoleButtons(state.player, state.selectedRole, handleRoleChange);
  }
}

async function handleLoadDemo() {
  clearAlert();
  setLoading(true, 'Cargando jugador de ejemplo...', 'Preparando 20 partidas de Ranked Solo/Duo en Modo Demo.');
  try {
    const summary = await fetchDemoPlayer();
    setPlayer(summary);
    renderGoalScreen(summary, state.selectedRole, handleRoleChange);
    navigateTo('goal');
    if (summary.notice) {
      showAlert({
        type: 'info',
        title: 'Modo Demo activado',
        message: summary.notice,
      });
    }
  } catch (err) {
    showAlert({
      type: 'error',
      title: 'No se pudo cargar el Modo Demo',
      message: err.message,
    });
  } finally {
    setLoading(false);
  }
}

async function handleLookupSubmit(event) {
  event.preventDefault();
  clearAlert();

  const gameName = document.getElementById('input-game-name').value.trim();
  const tagLine = document.getElementById('input-tag-line').value.trim().replace(/^#/, '');
  const region = document.getElementById('input-region').value;

  if (!gameName || !tagLine) {
    showAlert({
      type: 'warning',
      title: 'Datos incompletos',
      message: 'Introduce tu Riot ID y tu #TAG para consultar tu cuenta.',
    });
    return;
  }

  setLoading(
    true,
    `Consultando ${gameName}#${tagLine}...`,
    'Obteniendo rango Solo/Duo y últimas 20 partidas mediante la API de Riot.'
  );

  try {
    const summary = await lookupPlayer({ gameName, tagLine, region });
    setPlayer(summary);
    renderGoalScreen(summary, state.selectedRole, handleRoleChange);
    navigateTo('goal');
    if (summary.notice) {
      showAlert({
        type: 'info',
        title: 'Consulta optimizada',
        message: summary.notice,
      });
    }
  } catch (err) {
    const actions = [];
    if (err instanceof ApiError && err.code === 'RIOT_KEY_INVALID') {
      actions.push({
        label: 'Entrar en Modo Demo',
        onClick: handleLoadDemo,
      });
    }
    showAlert({
      type: 'error',
      title: err instanceof ApiError && err.code === 'RIOT_KEY_INVALID'
        ? 'API Key de Riot no disponible o caducada'
        : 'No se pudo consultar la cuenta',
      message: err.message,
      actions,
    });
  } finally {
    setLoading(false);
  }
}

async function handleGoalSubmit(event) {
  event.preventDefault();
  clearAlert();

  if (!state.player) {
    navigateTo('search');
    return;
  }

  const rawTarget = document.getElementById('select-target-rank').value;
  const [targetTier, rawDivision] = rawTarget.split('|');
  const targetDivision = rawDivision || null;
  const timeframeValue = Number.parseInt(document.getElementById('input-timeframe-value').value, 10);
  const timeframeUnit = document.getElementById('select-timeframe-unit').value;
  const lpGainRaw = Number.parseInt(document.getElementById('input-lp-gain').value, 10);
  const lpLossRaw = Number.parseInt(document.getElementById('input-lp-loss').value, 10);

  setLoading(
    true,
    'Ejecutando simulación y análisis...',
    'Corriendo 1.000 trayectorias de Montecarlo, calculando brechas y generando el plan del Coach.'
  );

  try {
    const result = await analyzeGoal({
      puuid: state.player.puuid,
      region: state.player.region,
      is_demo: state.player.is_demo,
      role: state.selectedRole,
      target_tier: targetTier,
      target_division: targetDivision,
      timeframe_value: Number.isNaN(timeframeValue) ? 8 : timeframeValue,
      timeframe_unit: timeframeUnit,
      lp_gain: Number.isNaN(lpGainRaw) ? null : lpGainRaw,
      lp_loss: Number.isNaN(lpLossRaw) ? null : lpLossRaw,
    });

    setAnalysis(result);
    navigateTo('dashboard');
    renderDashboard(result, {
      onEditGoal: () => {
        clearAlert();
        navigateTo('goal');
      },
      onNewSearch: () => {
        clearAlert();
        destroyCharts();
        navigateTo('search');
      },
    });
  } catch (err) {
    showAlert({
      type: 'error',
      title: 'Error al generar el plan prescriptivo',
      message: err.message,
    });
  } finally {
    setLoading(false);
  }
}

async function handleDuoDemo() {
  clearAlert();
  setLoading(true, 'Cargando DuoQ de ejemplo...', 'Preparando KairoEUW (Mid) + VexenEUW (Jungla) con 12 partidas compartidas.');
  try {
    const duoSummary = await fetchDemoDuo();
    setMode('duo');
    setDuoSummary(duoSummary);
    renderDuoGoalScreen(
      duoSummary,
      state.duoRoleA,
      state.duoRoleB,
      handleDuoRoleAChange,
      handleDuoRoleBChange
    );
    navigateTo('duo-goal');
    if (duoSummary.notice) {
      showAlert({ type: 'info', title: 'Modo DuoQ Demo activado', message: duoSummary.notice });
    }
  } catch (err) {
    showAlert({ type: 'error', title: 'No se pudo cargar DuoQ Demo', message: err.message });
  } finally {
    setLoading(false);
  }
}

function handleDuoRoleAChange(role) {
  setDuoRoleA(role);
  if (state.duoSummary) {
    renderDuoRoles(state.duoSummary, state.duoRoleA, state.duoRoleB, handleDuoRoleAChange, handleDuoRoleBChange);
  }
}

function handleDuoRoleBChange(role) {
  setDuoRoleB(role);
  if (state.duoSummary) {
    renderDuoRoles(state.duoSummary, state.duoRoleA, state.duoRoleB, handleDuoRoleAChange, handleDuoRoleBChange);
  }
}

async function handleDuoLookupSubmit(event) {
  event.preventDefault();
  clearAlert();

  const aName = document.getElementById('duo-a-name').value.trim();
  const aTag = document.getElementById('duo-a-tag').value.trim().replace(/^#/, '');
  const aRegion = document.getElementById('duo-a-region').value;
  const bName = document.getElementById('duo-b-name').value.trim();
  const bTag = document.getElementById('duo-b-tag').value.trim().replace(/^#/, '');
  const bRegion = document.getElementById('duo-b-region').value;

  if (!aName || !aTag || !bName || !bTag) {
    showAlert({
      type: 'warning',
      title: 'Datos incompletos',
      message: 'Introduce Riot ID y #TAG de ambos jugadores para analizar el Dúo o comparativa 1vs1.',
    });
    return;
  }

  setLoading(
    true,
    `Consultando ${aName}#${aTag} y ${bName}#${bTag}...`,
    'Obteniendo ligas, últimas 20 partidas y cruces compartidos en Riot API.'
  );

  try {
    const duoSummary = await lookupDuo({
      playerA: { gameName: aName, tagLine: aTag, region: aRegion },
      playerB: { gameName: bName, tagLine: bTag, region: bRegion },
    });
    setMode('duo');
    setDuoSummary(duoSummary);
    renderDuoGoalScreen(
      duoSummary,
      state.duoRoleA,
      state.duoRoleB,
      handleDuoRoleAChange,
      handleDuoRoleBChange
    );
    navigateTo('duo-goal');
    if (duoSummary.notice) {
      showAlert({ type: 'info', title: 'Consulta DuoQ optimizada', message: duoSummary.notice });
    }
  } catch (err) {
    const actions = [];
    if (err instanceof ApiError && err.code === 'RIOT_KEY_INVALID') {
      actions.push({ label: 'Probar DuoQ Demo', onClick: handleDuoDemo });
    }
    showAlert({
      type: 'error',
      title: 'No se pudo consultar el Dúo',
      message: err.message,
      actions,
    });
  } finally {
    setLoading(false);
  }
}

async function handleDuoGoalSubmit(event) {
  event.preventDefault();
  clearAlert();
  if (!state.duoSummary) {
    navigateTo('search');
    return;
  }

  const rawTarget = document.getElementById('select-duo-target-rank').value;
  const [targetTier, rawDivision] = rawTarget.split('|');
  const timeframeValue = Number.parseInt(document.getElementById('input-duo-timeframe-value').value, 10);
  const timeframeUnit = document.getElementById('select-duo-timeframe-unit').value;
  const parseOptInt = (id) => {
    const v = Number.parseInt(document.getElementById(id).value, 10);
    return Number.isNaN(v) ? null : v;
  };

  setLoading(
    true,
    'Analizando sinergia, ML y Montecarlo conjunto...',
    'Cruzando partidas compartidas, métricas cara a cara y 1.000 simulaciones.'
  );

  try {
    const result = await analyzeDuo({
      puuid_a: state.duoSummary.player_a.puuid,
      region_a: state.duoSummary.player_a.region,
      role_a: state.duoRoleA,
      puuid_b: state.duoSummary.player_b.puuid,
      region_b: state.duoSummary.player_b.region,
      role_b: state.duoRoleB,
      is_demo: state.duoSummary.is_demo,
      target_tier: targetTier,
      target_division: rawDivision || null,
      timeframe_value: Number.isNaN(timeframeValue) ? 8 : timeframeValue,
      timeframe_unit: timeframeUnit,
      lp_gain_a: parseOptInt('input-duo-lp-gain-a'),
      lp_loss_a: parseOptInt('input-duo-lp-loss-a'),
      lp_gain_b: parseOptInt('input-duo-lp-gain-b'),
      lp_loss_b: parseOptInt('input-duo-lp-loss-b'),
    });

    setDuoAnalysis(result);
    navigateTo('duo-dashboard');
    renderDuoDashboard(result, {
      onEditGoal: () => {
        clearAlert();
        navigateTo('duo-goal');
      },
      onNewSearch: () => {
        clearAlert();
        destroyCharts();
        navigateTo('search');
      },
    });
  } catch (err) {
    showAlert({ type: 'error', title: 'Error al analizar Dúo', message: err.message });
  } finally {
    setLoading(false);
  }
}

async function bootstrap() {
  document.getElementById('tab-mode-solo').addEventListener('click', () => {
    setMode('solo');
    setSearchMode('solo');
    clearAlert();
  });
  document.getElementById('tab-mode-duo').addEventListener('click', () => {
    setMode('duo');
    setSearchMode('duo');
    clearAlert();
  });
  document.getElementById('lookup-form').addEventListener('submit', handleLookupSubmit);
  document.getElementById('btn-demo').addEventListener('click', handleLoadDemo);
  document.getElementById('goal-form').addEventListener('submit', handleGoalSubmit);
  document.getElementById('duo-lookup-form').addEventListener('submit', handleDuoLookupSubmit);
  document.getElementById('btn-duo-demo').addEventListener('click', handleDuoDemo);
  document.getElementById('duo-goal-form').addEventListener('submit', handleDuoGoalSubmit);
  document.getElementById('btn-duo-back-search').addEventListener('click', () => {
    clearAlert();
    navigateTo('search');
  });
  document.getElementById('btn-back-search').addEventListener('click', () => {
    clearAlert();
    navigateTo('search');
  });
  document.getElementById('brand-home-btn').addEventListener('click', () => {
    clearAlert();
    destroyCharts();
    navigateTo('search');
  });

  try {
    const [health, metadata] = await Promise.all([fetchHealth(), fetchMetadata()]);
    state.health = health;
    state.metadata = metadata;
    updateSystemStatus(health);
    if (metadata && Array.isArray(metadata.regions)) {
      populateRegionsSelect(metadata.regions);
    }
  } catch {
    updateSystemStatus(null);
  }
}

document.addEventListener('DOMContentLoaded', bootstrap);
