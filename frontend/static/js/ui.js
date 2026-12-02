/**
 * Safe DOM rendering helpers for the 3 SPA screens.
 */

import { renderMonteCarloChart, renderRadarChart } from './charts.js';

const TIER_STYLES = {
  UNRANKED: 'text-slate-300 border-slate-600 bg-slate-800/70',
  IRON: 'text-stone-300 border-stone-500/50 bg-stone-800/60',
  BRONZE: 'text-amber-500 border-amber-700/60 bg-amber-950/50',
  SILVER: 'text-slate-200 border-slate-400/50 bg-slate-800/60',
  GOLD: 'text-amber-300 border-amber-400/60 bg-amber-500/15',
  PLATINUM: 'text-teal-300 border-teal-400/60 bg-teal-500/15',
  EMERALD: 'text-emerald-300 border-emerald-400/60 bg-emerald-500/15',
  DIAMOND: 'text-sky-300 border-sky-400/60 bg-sky-500/15',
  MASTER: 'text-purple-300 border-purple-400/60 bg-purple-500/15',
  GRANDMASTER: 'text-rose-300 border-rose-400/60 bg-rose-500/15',
  CHALLENGER: 'text-yellow-200 border-cyan-300/70 bg-gradient-to-r from-amber-500/20 to-cyan-500/20',
};

const TIER_SPANISH = {
  IRON: 'Hierro',
  BRONZE: 'Bronce',
  SILVER: 'Plata',
  GOLD: 'Oro',
  PLATINUM: 'Platino',
  EMERALD: 'Esmeralda',
  DIAMOND: 'Diamante',
  MASTER: 'Master',
  GRANDMASTER: 'Grandmaster',
  CHALLENGER: 'Challenger',
};

const ROLE_OPTIONS = [
  { code: 'TOP', label: 'Top' },
  { code: 'JUNGLE', label: 'Jungla' },
  { code: 'MIDDLE', label: 'Mid' },
  { code: 'BOTTOM', label: 'ADC / Bot' },
  { code: 'UTILITY', label: 'Support' },
];

export function escapeHtml(value) {
  return String(value ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

export function setLoading(isLoading, title = 'Procesando datos...', subtitle = '') {
  const overlay = document.getElementById('loading-overlay');
  const titleEl = document.getElementById('loading-title');
  const subtitleEl = document.getElementById('loading-subtitle');
  if (isLoading) {
    titleEl.textContent = title;
    subtitleEl.textContent = subtitle;
    overlay.classList.remove('hidden');
  } else {
    overlay.classList.add('hidden');
  }
}

export function showAlert({ type = 'warning', title, message, actions = [] }) {
  const box = document.getElementById('global-alert');
  const iconEl = document.getElementById('global-alert-icon');
  const titleEl = document.getElementById('global-alert-title');
  const msgEl = document.getElementById('global-alert-message');
  const actionsEl = document.getElementById('global-alert-actions');

  const palettes = {
    error: 'bg-rose-950/70 border-rose-500/50 text-rose-100',
    warning: 'bg-amber-950/70 border-amber-500/50 text-amber-100',
    info: 'bg-cyan-950/70 border-cyan-500/40 text-cyan-100',
  };

  box.className = `mb-6 rounded-xl border p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 ${palettes[type] || palettes.warning}`;
  iconEl.textContent = type === 'error' ? '⛔' : type === 'info' ? 'ℹ️' : '⚠️';
  titleEl.textContent = title;
  msgEl.textContent = message;

  actionsEl.innerHTML = '';
  for (const action of actions) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = action.label;
    btn.className =
      'rounded-lg bg-slate-900/90 hover:bg-slate-800 border border-slate-600 px-3 py-1.5 text-xs font-semibold text-white transition cursor-pointer';
    btn.addEventListener('click', action.onClick);
    actionsEl.appendChild(btn);
  }
}

export function clearAlert() {
  document.getElementById('global-alert').classList.add('hidden');
}

export function updateSystemStatus(health) {
  const dot = document.getElementById('status-dot');
  const text = document.getElementById('status-text');
  if (!health) {
    dot.className = 'w-2 h-2 rounded-full bg-rose-400';
    text.textContent = 'Backend desconectado';
    return;
  }

  if (health.riot_api_configured) {
    dot.className = 'w-2 h-2 rounded-full bg-emerald-400';
    if (health.coach_mode === 'expert') {
      text.textContent = health.ml_model_ready
        ? 'Riot API · ML & Experto'
        : 'Riot API lista · Experto local';
    } else {
      text.textContent = health.openrouter_configured
        ? 'Riot API + OpenRouter listos'
        : 'Riot API lista · Experto local';
    }
  } else {
    dot.className = 'w-2 h-2 rounded-full bg-amber-400';
    text.textContent = health.ml_model_ready
      ? 'Modo Demo · ML & Experto listos'
      : 'Sin Riot Key · Modo Demo listo';
  }
}

export function populateRegionsSelect(regions) {
  const select = document.getElementById('input-region');
  select.innerHTML = '';
  for (const region of regions) {
    const opt = document.createElement('option');
    opt.value = region.code;
    opt.textContent = region.label;
    select.appendChild(opt);
  }
}

export function showScreen(screenName) {
  const screens = {
    search: document.getElementById('screen-search'),
    goal: document.getElementById('screen-goal'),
    dashboard: document.getElementById('screen-dashboard'),
  };

  Object.entries(screens).forEach(([name, el]) => {
    el.classList.toggle('hidden', name !== screenName);
  });

  const stepOrder = { search: 1, goal: 2, dashboard: 3 };
  const currentStep = stepOrder[screenName] || 1;
  [1, 2, 3].forEach((idx) => {
    const pill = document.getElementById(`step-pill-${idx}`);
    pill.classList.remove('step-active', 'step-done');
    if (idx === currentStep) {
      pill.classList.add('step-active');
    } else if (idx < currentStep) {
      pill.classList.add('step-done');
    }
  });

  window.scrollTo({ top: 0, behavior: 'smooth' });
}

export function renderRoleButtons(player, selectedRole, onRoleChange) {
  const roleGrid = document.getElementById('role-selector-grid');
  roleGrid.innerHTML = '';
  for (const role of ROLE_OPTIONS) {
    const count = (player.role_counts && player.role_counts[role.code]) || 0;
    const isDetected = player.detected_role === role.code;
    const isSelected = selectedRole === role.code;

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = `role-btn rounded-xl p-3 text-left cursor-pointer ${isSelected ? 'role-selected' : ''}`;
    btn.innerHTML = `
      <div class="flex items-center justify-between gap-1">
        <span class="font-semibold text-sm text-white">${escapeHtml(role.label)}</span>
        ${isDetected ? '<span class="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 font-semibold">Auto</span>' : ''}
      </div>
      <div class="text-[11px] text-slate-400 mt-1">${count} ${count === 1 ? 'partida' : 'partidas'}</div>
    `;
    btn.addEventListener('click', () => onRoleChange(role.code));
    roleGrid.appendChild(btn);
  }
}

export function renderGoalScreen(player, selectedRole, onRoleChange) {
  const snapshot = document.getElementById('player-snapshot-card');
  const tierStyle = TIER_STYLES[player.current_rank.tier] || TIER_STYLES.UNRANKED;
  const totalSeasonGames = player.current_rank.wins + player.current_rank.losses;

  snapshot.innerHTML = `
    <div class="flex flex-col md:flex-row md:items-center justify-between gap-5">
      <div class="space-y-2">
        <div class="flex flex-wrap items-center gap-2">
          <h3 class="font-display text-2xl sm:text-3xl font-bold text-white">
            ${escapeHtml(player.game_name)}<span class="text-slate-400 font-normal">#${escapeHtml(player.tag_line)}</span>
          </h3>
          <span class="px-2.5 py-0.5 rounded-md bg-slate-800 border border-slate-700 text-xs font-semibold text-slate-300">
            ${escapeHtml(player.region)}
          </span>
          ${
            player.is_demo
              ? '<span class="px-2.5 py-0.5 rounded-md bg-cyan-500/15 border border-cyan-500/40 text-xs font-semibold text-cyan-300">Modo Demo</span>'
              : player.cache_hit
                ? '<span class="px-2.5 py-0.5 rounded-md bg-emerald-500/15 border border-emerald-500/40 text-xs font-semibold text-emerald-300">Caché SQLite</span>'
                : ''
          }
        </div>
        <p class="text-xs text-slate-400">
          Nivel ${escapeHtml(player.summoner_level)} · ${escapeHtml(player.recent_metrics.games_analyzed)} partidas válidas Solo/Duo analizadas (remakes filtrados)
        </p>
      </div>

      <div class="flex flex-wrap items-center gap-3">
        <div class="rounded-xl border px-4 py-2.5 ${tierStyle}">
          <div class="text-[11px] uppercase tracking-wider opacity-80">Ranked Solo/Duo</div>
          <div class="font-display text-xl font-bold">
            ${escapeHtml(player.current_rank.display_name)}
            ${player.current_rank.tier !== 'UNRANKED' ? `<span class="text-sm font-semibold opacity-90">· ${escapeHtml(player.current_rank.lp)} LP</span>` : ''}
          </div>
          <div class="text-xs opacity-90">
            ${
              totalSeasonGames > 0
                ? `${escapeHtml(player.current_rank.wins)}V / ${escapeHtml(player.current_rank.losses)}D (${escapeHtml(player.current_rank.winrate_pct)}% WR)`
                : `Últimas ${escapeHtml(player.recent_metrics.games_analyzed)}: ${escapeHtml(player.recent_metrics.recent_winrate_pct)}% WR`
            }
          </div>
        </div>
      </div>
    </div>
  `;

  renderRoleButtons(player, selectedRole, onRoleChange);

  // Target rank dropdown grouped by Tier
  const targetSelect = document.getElementById('select-target-rank');
  targetSelect.innerHTML = '';
  const grouped = new Map();
  for (const opt of player.available_targets) {
    if (!grouped.has(opt.tier)) grouped.set(opt.tier, []);
    grouped.get(opt.tier).push(opt);
  }

  let defaultOptionValue = null;
  for (const [tier, items] of grouped.entries()) {
    const groupEl = document.createElement('optgroup');
    groupEl.label = TIER_SPANISH[tier] || tier;
    for (const item of items) {
      const value = `${item.tier}|${item.division || ''}`;
      const optionEl = document.createElement('option');
      optionEl.value = value;
      optionEl.textContent = item.display_name;
      groupEl.appendChild(optionEl);

      if (!defaultOptionValue && item.tier !== player.current_rank.tier && (item.division === 'IV' || !item.division)) {
        defaultOptionValue = value;
      }
    }
    targetSelect.appendChild(groupEl);
  }
  if (defaultOptionValue) {
    targetSelect.value = defaultOptionValue;
  }

  // Estimated LP fields
  document.getElementById('input-lp-gain').value = player.estimated_lp_gain;
  document.getElementById('input-lp-loss').value = player.estimated_lp_loss;

  // Champions list
  const champList = document.getElementById('goal-champions-list');
  if (!player.top_champions || player.top_champions.length === 0) {
    champList.innerHTML = '<p class="text-xs text-slate-400">Sin partidas recientes disponibles.</p>';
  } else {
    champList.innerHTML = player.top_champions
      .map(
        (champ) => `
          <div class="rounded-xl bg-[#040c18]/90 border border-[#1e2f47] px-4 py-3 flex items-center justify-between gap-3">
            <div>
              <div class="font-semibold text-sm text-[#f0e6d2]">${escapeHtml(champ.champion_name)}</div>
              <div class="text-xs text-[#a09b8c]">
                ${escapeHtml(champ.games)} part. · ${escapeHtml(champ.avg_cs_per_min)} CS/min · ${escapeHtml(champ.avg_kda)} KDA
              </div>
            </div>
            <div class="text-right">
              <div class="text-sm font-bold ${champ.winrate_pct >= 50 ? 'text-[#0ac8b9]' : 'text-rose-300'}">
                ${escapeHtml(champ.winrate_pct)}% WR
              </div>
              <div class="text-[11px] text-[#7a7d85]">${escapeHtml(champ.wins)}V - ${escapeHtml(champ.losses)}D</div>
            </div>
          </div>
        `
      )
      .join('');
  }
}

export function renderDashboard(analysis, { onEditGoal, onNewSearch }) {
  const header = document.getElementById('dashboard-header');
  const currStyle = TIER_STYLES[analysis.current_rank.tier] || TIER_STYLES.UNRANKED;
  const targetStyle = TIER_STYLES[analysis.target_rank.tier] || TIER_STYLES.PLATINUM;
  const unitLabel = analysis.timeframe_unit === 'weeks' ? 'semanas' : 'meses';

  header.innerHTML = `
    <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
      <div class="space-y-2">
        <div class="flex flex-wrap items-center gap-2">
          <h2 class="font-display text-2xl sm:text-3xl font-bold text-white">
            ${escapeHtml(analysis.player_name)}<span class="text-slate-400 font-normal">#${escapeHtml(analysis.tag_line)}</span>
          </h2>
          <span class="px-2.5 py-0.5 rounded-md bg-slate-800 border border-slate-700 text-xs font-semibold text-slate-300">
            ${escapeHtml(analysis.role_label)}
          </span>
          <span class="px-2.5 py-0.5 rounded-md bg-slate-800 border border-slate-700 text-xs text-slate-300">
            Plazo: ${escapeHtml(analysis.timeframe_value)} ${unitLabel} (${escapeHtml(analysis.deadline_days)} días)
          </span>
          ${
            analysis.is_demo
              ? '<span class="px-2.5 py-0.5 rounded-md bg-cyan-500/15 border border-cyan-500/40 text-xs font-semibold text-cyan-300">Modo Demo</span>'
              : ''
          }
        </div>
        <div class="flex flex-wrap items-center gap-2.5 text-sm">
          <span class="px-3 py-1 rounded-lg border font-semibold ${currStyle}">
            ${escapeHtml(analysis.current_rank.display_name)} (${escapeHtml(analysis.current_rank.lp)} LP)
          </span>
          <span class="text-cyan-400 font-bold">→</span>
          <span class="px-3 py-1 rounded-lg border font-semibold ${targetStyle}">
            ${escapeHtml(analysis.target_rank.display_name)}
          </span>
          <span class="text-xs text-slate-400 ml-1">
            +${escapeHtml(analysis.montecarlo.lp_needed)} LP netos objetivo
          </span>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <button id="btn-dash-edit-goal" type="button" class="rounded-xl border border-[#0ac8b9]/50 bg-[#0ac8b9]/10 hover:bg-[#0ac8b9]/20 px-4 py-2 text-xs font-semibold text-[#a8fff8] transition cursor-pointer">
          Ajustar objetivo
        </button>
        <button id="btn-dash-new-search" type="button" class="rounded-xl border border-[#785a28]/60 bg-[#091428] hover:border-[#c89b3c] px-4 py-2 text-xs font-semibold text-[#f0e6d2] transition cursor-pointer">
          Nueva búsqueda
        </button>
      </div>
    </div>
  `;

  document.getElementById('btn-dash-edit-goal').addEventListener('click', onEditGoal);
  document.getElementById('btn-dash-new-search').addEventListener('click', onNewSearch);

  // Monte Carlo cards
  const mc = analysis.montecarlo;
  const curr = mc.current_scenario;
  const imp = mc.improved_scenario;

  const badgeClass = curr.reachable
    ? curr.feasibility_label.includes('Muy realista')
      ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300'
      : curr.feasibility_label.includes('Exigente')
        ? 'bg-cyan-500/15 border-cyan-500/40 text-cyan-300'
        : 'bg-amber-500/15 border-amber-500/40 text-amber-300'
    : 'bg-rose-500/15 border-rose-500/40 text-rose-300';

  document.getElementById('montecarlo-cards').innerHTML = `
    <div class="glass-card rounded-2xl p-5 space-y-4 border border-cyan-500/25">
      <div class="flex items-start justify-between gap-2">
        <div>
          <p class="text-[11px] uppercase tracking-wider text-cyan-400 font-semibold">Escenario Actual</p>
          <h3 class="font-display text-xl font-bold text-white">${escapeHtml(curr.winrate_pct)}% Winrate</h3>
        </div>
        <span class="px-2.5 py-1 rounded-full border text-[11px] font-semibold ${badgeClass}">
          ${escapeHtml(curr.feasibility_label)}
        </span>
      </div>

      ${
        curr.reachable && curr.games_p50 !== null
          ? `
            <div class="grid grid-cols-2 gap-3">
              <div class="rounded-xl bg-[#040c18]/90 border border-[#1e2f47] p-3">
                <div class="text-[11px] text-[#a09b8c]">Mediana (P50)</div>
                <div class="font-display text-2xl font-bold text-[#f0e6d2]">${escapeHtml(curr.games_p50)} <span class="text-xs font-normal text-[#a09b8c]">part.</span></div>
                <div class="text-[11px] text-[#7a7d85]">Rango P25–P75: ${escapeHtml(curr.games_p25)}–${escapeHtml(curr.games_p75)}</div>
              </div>
              <div class="rounded-xl bg-[#040c18]/90 border border-[#1e2f47] p-3">
                <div class="text-[11px] text-[#a09b8c]">Ritmo necesario</div>
                <div class="font-display text-2xl font-bold text-[#0ac8b9]">${escapeHtml(curr.games_per_day_p50)} <span class="text-xs font-normal text-[#a09b8c]">/día</span></div>
                <div class="text-[11px] text-[#7a7d85]">Rango: ${escapeHtml(curr.games_per_day_p25)}–${escapeHtml(curr.games_per_day_p75)}/día</div>
              </div>
            </div>
          `
          : `
            <div class="rounded-xl bg-rose-950/40 border border-rose-500/35 p-3.5 text-xs text-rose-200 leading-relaxed">
              Con <strong>${escapeHtml(curr.winrate_pct)}% WR</strong> y <strong>+${escapeHtml(curr.lp_gain)}/-${escapeHtml(curr.lp_loss)} LP</strong>
              (EV ${curr.expected_lp_per_game >= 0 ? '+' : ''}${escapeHtml(curr.expected_lp_per_game)} LP/part.), el ascenso no converge en 1.500 partidas.
              Necesitas al menos <strong>${escapeHtml(mc.recommended_min_winrate_pct)}% WR</strong>.
            </div>
          `
      }

      <div class="flex items-center justify-between text-xs text-slate-400 pt-1 border-t border-slate-800/80">
        <span>EV: <strong class="${curr.expected_lp_per_game > 0 ? 'text-emerald-300' : 'text-rose-300'}">${curr.expected_lp_per_game >= 0 ? '+' : ''}${escapeHtml(curr.expected_lp_per_game)} LP/part.</strong></span>
        <span>+${escapeHtml(curr.lp_gain)} / -${escapeHtml(curr.lp_loss)} LP</span>
      </div>
    </div>

    <div class="glass-card rounded-2xl p-5 space-y-4 border border-emerald-500/30">
      <div class="flex items-start justify-between gap-2">
        <div>
          <p class="text-[11px] uppercase tracking-wider text-emerald-400 font-semibold">${escapeHtml(imp.label)}</p>
          <h3 class="font-display text-xl font-bold text-white">${escapeHtml(imp.winrate_pct)}% Winrate</h3>
        </div>
        ${
          mc.games_saved_p50 !== null && mc.games_saved_p50 > 0
            ? `<span class="px-2.5 py-1 rounded-full border border-emerald-500/40 bg-emerald-500/15 text-[11px] font-semibold text-emerald-300">-${escapeHtml(mc.games_saved_p50)} partidas</span>`
            : '<span class="px-2.5 py-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 text-[11px] font-semibold text-emerald-300">Comparativa</span>'
        }
      </div>

      ${
        imp.reachable && imp.games_p50 !== null
          ? `
            <div class="grid grid-cols-2 gap-3">
              <div class="rounded-xl bg-[#040c18]/90 border border-[#1e2f47] p-3">
                <div class="text-[11px] text-[#a09b8c]">Mediana (P50)</div>
                <div class="font-display text-2xl font-bold text-emerald-300">${escapeHtml(imp.games_p50)} <span class="text-xs font-normal text-[#a09b8c]">part.</span></div>
                <div class="text-[11px] text-[#7a7d85]">Rango P25–P75: ${escapeHtml(imp.games_p25)}–${escapeHtml(imp.games_p75)}</div>
              </div>
              <div class="rounded-xl bg-[#040c18]/90 border border-[#1e2f47] p-3">
                <div class="text-[11px] text-[#a09b8c]">Nuevo ritmo</div>
                <div class="font-display text-2xl font-bold text-[#f0e6d2]">${escapeHtml(imp.games_per_day_p50)} <span class="text-xs font-normal text-[#a09b8c]">/día</span></div>
                <div class="text-[11px] text-emerald-400/90">
                  ${mc.games_per_day_saved_p50 ? `Ahorras ${escapeHtml(mc.games_per_day_saved_p50)}/día` : escapeHtml(imp.feasibility_label)}
                </div>
              </div>
            </div>
          `
          : `
            <div class="rounded-xl bg-slate-950/70 border border-slate-800 p-3.5 text-xs text-slate-300">
              Incluso con +3% WR (${escapeHtml(imp.winrate_pct)}%), necesitarías mejorar tu winrate hacia <strong>${escapeHtml(mc.recommended_min_winrate_pct)}%</strong> para un ascenso consistente.
            </div>
          `
      }

      <div class="flex items-center justify-between text-xs text-slate-400 pt-1 border-t border-slate-800/80">
        <span>EV: <strong class="${imp.expected_lp_per_game > 0 ? 'text-emerald-300' : 'text-rose-300'}">${imp.expected_lp_per_game >= 0 ? '+' : ''}${escapeHtml(imp.expected_lp_per_game)} LP/part.</strong></span>
        <span>WR rec. plazo: <strong class="text-amber-300">${escapeHtml(mc.recommended_min_winrate_pct)}%</strong></span>
      </div>
    </div>
  `;

  document.getElementById('montecarlo-insight-banner').innerHTML = `
    <div class="flex items-start gap-3">
      <span class="text-cyan-400 font-bold">📊</span>
      <div class="space-y-1">
        <p class="text-slate-200 font-medium">${escapeHtml(curr.note)}</p>
        <p class="text-slate-400 text-xs">
          Simulación ejecutada con 1.000 trayectorias estocásticas en Python/NumPy (+${escapeHtml(curr.lp_gain)}/-${escapeHtml(curr.lp_loss)} LP).
        </p>
      </div>
    </div>
  `;

  // Charts
  renderMonteCarloChart(document.getElementById('montecarlo-chart'), mc);
  renderRadarChart(
    document.getElementById('radar-chart'),
    analysis.radar_comparisons,
    analysis.target_rank.display_name,
    analysis.role_label
  );

  // Metrics breakdown table
  const metricsContainer = document.getElementById('metrics-table-container');
  metricsContainer.innerHTML = analysis.radar_comparisons
    .map((metric) => {
      const statusPill =
        metric.status === 'above'
          ? '<span class="px-2 py-0.5 rounded-full bg-emerald-500/15 border border-emerald-500/40 text-emerald-300 text-[11px] font-semibold">Por encima</span>'
          : metric.status === 'below'
            ? '<span class="px-2 py-0.5 rounded-full bg-rose-500/15 border border-rose-500/40 text-rose-300 text-[11px] font-semibold">Brecha</span>'
            : '<span class="px-2 py-0.5 rounded-full bg-amber-500/15 border border-amber-500/40 text-amber-300 text-[11px] font-semibold">En objetivo</span>';

      const pctColor =
        metric.gap_pct >= 3
          ? 'text-emerald-300'
          : metric.gap_pct <= -3
            ? 'text-rose-300'
            : 'text-amber-200';

      const barPct = Math.max(10, Math.min(100, Math.round((metric.radar_player_score / 130) * 100)));
      const barColor =
        metric.status === 'above'
          ? 'bg-emerald-400'
          : metric.status === 'below'
            ? 'bg-rose-400'
            : 'bg-cyan-400';

      return `
        <div class="rounded-xl bg-[#040c18]/90 border border-[#1e2f47] p-3.5 space-y-2">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2">
              <span class="font-semibold text-sm text-[#f0e6d2]">${escapeHtml(metric.label)}</span>
              ${statusPill}
            </div>
            <div class="text-xs font-mono">
              <span class="text-[#0ac8b9] font-bold">${escapeHtml(metric.player_value)}</span>
              <span class="text-[#7a7d85]"> vs </span>
              <span class="text-[#c89b3c] font-semibold">${escapeHtml(metric.benchmark_value)} ${escapeHtml(metric.unit)}</span>
              <span class="ml-2 font-bold ${pctColor}">(${metric.gap_pct >= 0 ? '+' : ''}${escapeHtml(metric.gap_pct)}%)</span>
            </div>
          </div>
          <div class="w-full h-1.5 rounded-full bg-[#091428] overflow-hidden">
            <div class="h-full rounded-full ${barColor}" style="width: ${barPct}%"></div>
          </div>
        </div>
      `;
    })
    .join('');

  // ML Insights, Counterfactual Impact & Map/Tilt Telemetry
  const mlSection = document.getElementById('ml-insights-section');
  const ml = analysis.ml_insights;
  if (!ml) {
    mlSection.innerHTML = '';
    mlSection.classList.add('hidden');
  } else {
    mlSection.classList.remove('hidden');
    const card = ml.model_card;
    const sourceBadge =
      card.source === 'real_riot_api'
        ? `Riot API real (${escapeHtml(card.real_matches_count)} part.)`
        : `Bootstrap benchmarks (${escapeHtml(card.samples_trained)} muestras)`;
    const deltaSign = ml.lp_delta_vs_current >= 0 ? '+' : '';
    const deltaColor =
      ml.lp_delta_vs_current >= 100
        ? 'text-emerald-300'
        : ml.lp_delta_vs_current <= -100
          ? 'text-rose-300'
          : 'text-[#0ac8b9]';

    const impactsHtml =
      ml.metric_impacts && ml.metric_impacts.length > 0
        ? ml.metric_impacts
            .map((impItem) => {
              const barW = Math.max(12, Math.min(100, Math.round((impItem.estimated_wr_gain_pct / 6) * 100)));
              return `
                <div class="rounded-lg bg-[#040c18]/90 border border-[#1e2f47] p-2.5 space-y-1.5">
                  <div class="flex items-center justify-between text-xs">
                    <span class="font-semibold text-[#f0e6d2]">${escapeHtml(impItem.label)}</span>
                    <span class="font-mono font-bold text-emerald-300">+${escapeHtml(impItem.estimated_wr_gain_pct)}% WR</span>
                  </div>
                  <div class="flex items-center justify-between text-[11px] text-[#a09b8c]">
                    <span>Actual: ${escapeHtml(impItem.current_value)} → Meta: ${escapeHtml(impItem.target_value)}</span>
                  </div>
                  <div class="w-full h-1.5 rounded-full bg-[#091428] overflow-hidden">
                    <div class="h-full rounded-full bg-[#0ac8b9]" style="width: ${barW}%"></div>
                  </div>
                </div>
              `;
            })
            .join('')
        : '<div class="rounded-lg bg-[#040c18]/90 border border-[#1e2f47] p-3 text-xs text-[#a09b8c]">Tus métricas están en línea o por encima del rango objetivo.</div>';

    const tilt = ml.tilt_analysis;
    const tiltBadge =
      tilt.tilt_risk === 'alto'
        ? 'bg-rose-500/15 border-rose-500/40 text-rose-300'
        : tilt.tilt_risk === 'moderado'
          ? 'bg-amber-500/15 border-amber-500/40 text-amber-300'
          : 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300';

    const rm = analysis.recent_metrics;
    mlSection.innerHTML = `
      <div class="lg:col-span-4 glass-card rounded-2xl p-5 flex flex-col justify-between space-y-4">
        <div class="space-y-2">
          <div class="flex items-center justify-between gap-2">
            <span class="text-[11px] uppercase tracking-wider text-[#0ac8b9] font-semibold">Motor ML Explicable</span>
            <span class="text-[10px] px-2 py-0.5 rounded bg-[#091428] border border-[#1e2f47] text-[#c89b3c] font-semibold">Parche ${escapeHtml(card.patch)}</span>
          </div>
          <h3 class="font-display text-xl font-bold text-[#f0e6d2]">Rango Equivalente (ML)</h3>
          <div class="rounded-xl bg-[#040c18]/90 border border-[#1e2f47] p-3.5 space-y-1">
            <div class="font-display text-2xl font-bold text-[#c89b3c]">${escapeHtml(ml.equivalent_rank_display)}</div>
            <div class="text-xs text-[#a09b8c]">
              Diferencia vs liga actual: <strong class="${deltaColor}">${deltaSign}${escapeHtml(ml.lp_delta_vs_current)} LP</strong>
            </div>
            <div class="text-xs text-[#a09b8c]">
              Winrate predicho por rendimiento: <strong class="text-[#f0e6d2]">${escapeHtml(ml.predicted_winrate_pct)}%</strong>
            </div>
          </div>
        </div>
        <div class="pt-3 border-t border-[#1e2f47] text-[11px] text-[#a09b8c] space-y-1">
          <div>Origen: <strong class="text-[#f0e6d2]">${sourceBadge}</strong></div>
          <div>Validación CV: <strong class="text-[#0ac8b9]">AUC ${escapeHtml(card.win_model_auc)}</strong> · MAE Elo <strong class="text-[#f0e6d2]">±${escapeHtml(card.elo_model_mae_lp)} LP</strong></div>
        </div>
      </div>

      <div class="lg:col-span-4 glass-card rounded-2xl p-5 flex flex-col justify-between space-y-4">
        <div class="space-y-3">
          <div class="flex items-center justify-between gap-2">
            <span class="text-[11px] uppercase tracking-wider text-[#c89b3c] font-semibold">What-If Contrafactual</span>
            <span class="text-[11px] px-2 py-0.5 rounded-full bg-emerald-500/15 border border-emerald-500/40 text-emerald-300 font-semibold">+${escapeHtml(ml.combined_wr_gain_pct)}% WR pot.</span>
          </div>
          <h3 class="font-display text-xl font-bold text-[#f0e6d2]">Impacto real por brecha</h3>
          <div class="space-y-2">${impactsHtml}</div>
        </div>
        <div class="text-[11px] text-[#a09b8c] pt-2 border-t border-[#1e2f47]">
          Simula el cambio de probabilidad de victoria en modelo ML calibrado (<code>LogisticRegression</code>) al igualar cada métrica al rango objetivo.
        </div>
      </div>

      <div class="lg:col-span-4 glass-card rounded-2xl p-5 flex flex-col justify-between space-y-4">
        <div class="space-y-3">
          <div class="flex items-center justify-between gap-2">
            <span class="text-[11px] uppercase tracking-wider text-[#0ac8b9] font-semibold">Telemetría &amp; Tilt</span>
            <span class="text-[11px] px-2 py-0.5 rounded-full border font-semibold ${tiltBadge}">Tilt ${escapeHtml(tilt.tilt_risk)}</span>
          </div>
          <h3 class="font-display text-xl font-bold text-[#f0e6d2]">Mapa, Objetivos y Sesiones</h3>
          <div class="grid grid-cols-2 gap-2 text-xs">
            <div class="rounded-lg bg-[#040c18]/90 border border-[#1e2f47] p-2.5">
              <div class="text-[10px] text-[#a09b8c]">Control Wards / part.</div>
              <div class="font-display text-lg font-bold text-[#f0e6d2]">${escapeHtml(rm.control_wards_per_game)}</div>
            </div>
            <div class="rounded-lg bg-[#040c18]/90 border border-[#1e2f47] p-2.5">
              <div class="text-[10px] text-[#a09b8c]">CS al min 10</div>
              <div class="font-display text-lg font-bold text-[#f0e6d2]">${escapeHtml(rm.cs_at_10)}</div>
            </div>
            <div class="rounded-lg bg-[#040c18]/90 border border-[#1e2f47] p-2.5">
              <div class="text-[10px] text-[#a09b8c]">Daño a objetivos</div>
              <div class="font-display text-lg font-bold text-[#0ac8b9]">${escapeHtml(Math.round(rm.objective_damage_per_game))}</div>
            </div>
            <div class="rounded-lg bg-[#040c18]/90 border border-[#1e2f47] p-2.5">
              <div class="text-[10px] text-[#a09b8c]">Tiempo muerto</div>
              <div class="font-display text-lg font-bold text-[#c89b3c]">${escapeHtml(rm.time_dead_pct)}%</div>
            </div>
          </div>
        </div>
        <div class="rounded-lg bg-[#040c18]/90 border border-[#1e2f47] p-2.5 text-[11px] text-[#e6dfd1] leading-relaxed">
          ${escapeHtml(tilt.recommendation)}
        </div>
      </div>
    `;
  }

  // AI Coach Plan Section
  const coach = analysis.coach_plan;
  const coachBadge =
    coach.source === 'openrouter'
      ? `<span class="px-3 py-1 rounded-full bg-[#0ac8b9]/15 border border-[#0ac8b9]/45 text-[#a8fff8] text-xs font-semibold">Coach IA · OpenRouter (${escapeHtml(coach.model_used)})</span>`
      : coach.source === 'expert_ml'
        ? `<span class="px-3 py-1 rounded-full bg-emerald-500/15 border border-emerald-400/45 text-emerald-200 text-xs font-semibold">Sistema Experto + ML · ${escapeHtml(coach.model_used)}</span>`
        : `<span class="px-3 py-1 rounded-full bg-[#c89b3c]/15 border border-[#c89b3c]/45 text-[#f0e6d2] text-xs font-semibold">${escapeHtml(coach.model_used)}</span>`;

  document.getElementById('coach-section').innerHTML = `
    <div class="space-y-2 border-b border-[#785a28]/35 pb-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <p class="text-[11px] uppercase tracking-widest text-[#c89b3c] font-semibold">Plan de Acción Prescriptivo</p>
        ${coachBadge}
      </div>
      <h3 class="font-display text-2xl font-bold text-[#f0e6d2] leading-snug">${escapeHtml(coach.headline)}</h3>
    </div>

    <div class="grid grid-cols-1 lg:grid-cols-12 gap-4 items-stretch">
      <div class="lg:col-span-7 rounded-xl bg-[#040c18]/90 border border-[#1e2f47] p-4 sm:p-5 text-sm text-[#e6dfd1] leading-relaxed flex flex-col justify-between">
        <div>
          <div class="text-[11px] font-semibold uppercase tracking-wider text-[#0ac8b9] mb-1.5">Diagnóstico general</div>
          <p>${escapeHtml(coach.summary)}</p>
        </div>
      </div>
      <div class="lg:col-span-5 rounded-xl bg-[#c89b3c]/10 border border-[#c89b3c]/40 p-4 sm:p-5 text-sm text-[#f0e6d2] leading-relaxed flex flex-col justify-between">
        <div>
          <div class="text-[11px] font-semibold uppercase tracking-wider text-[#c89b3c] mb-1.5">Reality Check</div>
          <p>${escapeHtml(coach.reality_check)}</p>
        </div>
      </div>
    </div>

    <div class="space-y-3">
      <h4 class="font-display text-lg font-bold text-[#f0e6d2]">Brechas prioritarias que te separan de ${escapeHtml(analysis.target_rank.display_name)}</h4>
      <div class="grid grid-cols-1 md:grid-cols-3 gap-4">
        ${coach.priority_gaps
          .map(
            (gap, idx) => `
              <div class="rounded-xl bg-[#040c18]/90 border border-[#1e2f47] p-4 flex flex-col justify-between space-y-3">
                <div class="space-y-2">
                  <div class="flex items-center justify-between gap-2">
                    <span class="text-xs font-bold uppercase tracking-wider text-rose-300">Brecha #${idx + 1}</span>
                    <span class="text-[11px] px-2 py-0.5 rounded bg-[#0ac8b9]/12 text-[#0ac8b9] font-medium">${escapeHtml(gap.metric_label)}</span>
                  </div>
                  <p class="text-xs text-[#c7c2b6] leading-relaxed">${escapeHtml(gap.diagnosis)}</p>
                  <div class="rounded-lg bg-[#091428]/90 border border-[#1e2f47] p-2.5 text-xs text-[#f0e6d2] leading-relaxed">
                    <span class="text-[#0ac8b9] font-semibold">Acción concreta:</span> ${escapeHtml(gap.actionable_drill)}
                  </div>
                </div>
                <div class="pt-2 border-t border-[#1e2f47] text-[11px] font-semibold text-[#c89b3c]">
                  Meta: ${escapeHtml(gap.target_benchmark)}
                </div>
              </div>
            `
          )
          .join('')}
      </div>
    </div>

    <div class="grid grid-cols-1 lg:grid-cols-12 gap-5 pt-2">
      <div class="lg:col-span-7 space-y-3">
        <h4 class="font-display text-lg font-bold text-[#f0e6d2]">Consejos por campeones más jugados</h4>
        <div class="space-y-2.5">
          ${coach.champion_tips
            .map(
              (item) => `
                <div class="rounded-xl bg-[#040c18]/90 border border-[#1e2f47] p-3.5">
                  <div class="text-sm font-bold text-[#c89b3c] mb-1">${escapeHtml(item.champion_name)}</div>
                  <p class="text-xs text-[#c7c2b6] leading-relaxed">${escapeHtml(item.tip)}</p>
                </div>
              `
            )
            .join('')}
        </div>
      </div>

      <div class="lg:col-span-5 space-y-3">
        <h4 class="font-display text-lg font-bold text-[#f0e6d2]">Foco práctico semanal</h4>
        <ul class="space-y-2.5">
          ${coach.weekly_focus
            .map(
              (step) => `
                <li class="rounded-xl bg-[#040c18]/90 border border-[#1e2f47] p-3.5 text-xs text-[#e6dfd1] flex items-start gap-2.5">
                  <span class="text-[#0ac8b9] font-bold mt-0.5">✓</span>
                  <span class="leading-relaxed">${escapeHtml(step)}</span>
                </li>
              `
            )
            .join('')}
        </ul>
      </div>
    </div>
  `;
}
