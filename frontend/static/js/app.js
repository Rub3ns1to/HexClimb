/**
 * Main entrypoint wiring user interactions across the 3 SPA screens.
 */

import {
  ApiError,
  analyzeGoal,
  fetchDemoPlayer,
  fetchHealth,
  fetchMetadata,
  lookupPlayer,
} from './api.js';
import { destroyCharts } from './charts.js';
import { setAnalysis, setPlayer, setScreen, setSelectedRole, state } from './state.js';
import {
  clearAlert,
  populateRegionsSelect,
  renderDashboard,
  renderGoalScreen,
  renderRoleButtons,
  setLoading,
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

async function bootstrap() {
  document.getElementById('lookup-form').addEventListener('submit', handleLookupSubmit);
  document.getElementById('btn-demo').addEventListener('click', handleLoadDemo);
  document.getElementById('goal-form').addEventListener('submit', handleGoalSubmit);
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
