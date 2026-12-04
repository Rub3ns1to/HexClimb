/**
 * REST client for LoL Climb Coach FastAPI backend.
 */

export class ApiError extends Error {
  constructor(message, status, code = 'API_ERROR') {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

async function requestJson(url, options = {}) {
  const response = await fetch(url, {
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers || {}),
    },
    ...options,
  });

  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok) {
    const message =
      (payload && (payload.detail || payload.message)) ||
      `Error inesperado del servidor (HTTP ${response.status}).`;
    const code = (payload && payload.code) || 'API_ERROR';
    throw new ApiError(message, response.status, code);
  }

  return payload;
}

export async function fetchHealth() {
  return requestJson('/api/health');
}

export async function fetchMetadata() {
  return requestJson('/api/metadata');
}

export async function fetchDemoPlayer() {
  return requestJson('/api/demo');
}

export async function lookupPlayer({ gameName, tagLine, region }) {
  return requestJson('/api/player/lookup', {
    method: 'POST',
    body: JSON.stringify({
      game_name: gameName,
      tag_line: tagLine,
      region,
    }),
  });
}

export async function analyzeGoal(payload) {
  return requestJson('/api/analyze', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function fetchDemoDuo() {
  return requestJson('/api/duo/demo');
}

export async function lookupDuo({ playerA, playerB }) {
  return requestJson('/api/duo/lookup', {
    method: 'POST',
    body: JSON.stringify({
      player_a: {
        game_name: playerA.gameName,
        tag_line: playerA.tagLine,
        region: playerA.region,
      },
      player_b: {
        game_name: playerB.gameName,
        tag_line: playerB.tagLine,
        region: playerB.region,
      },
    }),
  });
}

export async function analyzeDuo(payload) {
  return requestJson('/api/duo/analyze', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}
