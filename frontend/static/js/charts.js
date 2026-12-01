/**
 * Chart.js renderers for Comparative Radar and Monte Carlo Distribution (Hextech palette).
 */

let radarChartInstance = null;
let mcChartInstance = null;

export function destroyCharts() {
  if (radarChartInstance) {
    radarChartInstance.destroy();
    radarChartInstance = null;
  }
  if (mcChartInstance) {
    mcChartInstance.destroy();
    mcChartInstance = null;
  }
}

export function renderRadarChart(canvas, comparisons, targetLabel, roleLabel) {
  if (radarChartInstance) {
    radarChartInstance.destroy();
    radarChartInstance = null;
  }

  const labels = comparisons.map((c) => c.label);
  const playerScores = comparisons.map((c) => c.radar_player_score);
  const benchmarkScores = comparisons.map((c) => c.radar_benchmark_score);

  radarChartInstance = new window.Chart(canvas, {
    type: 'radar',
    data: {
      labels,
      datasets: [
        {
          label: 'Tu media (últ. 20)',
          data: playerScores,
          backgroundColor: 'rgba(10, 200, 185, 0.22)',
          borderColor: '#0ac8b9',
          pointBackgroundColor: '#0ac8b9',
          pointBorderColor: '#010a13',
          pointHoverRadius: 6,
          borderWidth: 2.5,
        },
        {
          label: `Referencia ${targetLabel} (${roleLabel})`,
          data: benchmarkScores,
          backgroundColor: 'rgba(200, 155, 60, 0.14)',
          borderColor: '#c89b3c',
          borderDash: [5, 5],
          pointBackgroundColor: '#f0e6d2',
          pointBorderColor: '#010a13',
          borderWidth: 2,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        r: {
          min: 20,
          max: 145,
          ticks: {
            stepSize: 25,
            display: false,
          },
          grid: {
            color: 'rgba(200, 155, 60, 0.16)',
          },
          angleLines: {
            color: 'rgba(200, 155, 60, 0.16)',
          },
          pointLabels: {
            color: '#f0e6d2',
            font: {
              size: 11,
              weight: '600',
            },
          },
        },
      },
      plugins: {
        legend: {
          position: 'bottom',
          labels: {
            color: '#f0e6d2',
            padding: 16,
            boxWidth: 12,
            font: { size: 11 },
          },
        },
        tooltip: {
          backgroundColor: 'rgba(1, 10, 19, 0.96)',
          borderColor: 'rgba(200, 155, 60, 0.65)',
          borderWidth: 1,
          titleColor: '#f0e6d2',
          bodyColor: '#cdfaf6',
          padding: 10,
          callbacks: {
            label(context) {
              const comp = comparisons[context.dataIndex];
              if (!comp) return '';
              if (context.datasetIndex === 0) {
                return ` Tu media: ${comp.player_value} ${comp.unit} (índice ${comp.radar_player_score})`;
              }
              return ` Objetivo ${targetLabel}: ${comp.benchmark_value} ${comp.unit} (índice 100)`;
            },
          },
        },
      },
    },
  });
}

export function renderMonteCarloChart(canvas, mcComparison) {
  if (mcChartInstance) {
    mcChartInstance.destroy();
    mcChartInstance = null;
  }

  const current = mcComparison.current_scenario;
  const improved = mcComparison.improved_scenario;
  const activeScenario = current.histogram && current.histogram.length > 0 ? current : improved;
  const bins = activeScenario.histogram || [];

  const labels = bins.length > 0 ? bins.map((b) => b.label) : ['Sin convergencia'];
  const values = bins.length > 0 ? bins.map((b) => b.pct) : [0];
  const isFallbackImproved = !(current.histogram && current.histogram.length > 0) && bins.length > 0;

  mcChartInstance = new window.Chart(canvas, {
    type: 'bar',
    data: {
      labels,
      datasets: [
        {
          label: isFallbackImproved
            ? '% simulaciones (+3% WR)'
            : '% simulaciones (escenario actual)',
          data: values,
          backgroundColor: isFallbackImproved
            ? 'rgba(52, 211, 153, 0.68)'
            : 'rgba(10, 200, 185, 0.65)',
          borderColor: isFallbackImproved ? '#34d399' : '#0ac8b9',
          borderWidth: 1,
          borderRadius: 6,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        x: {
          title: {
            display: true,
            text: 'Partidas totales necesarias',
            color: '#a09b8c',
            font: { size: 11 },
          },
          ticks: { color: '#a09b8c', font: { size: 10 } },
          grid: { display: false },
        },
        y: {
          beginAtZero: true,
          title: {
            display: true,
            text: '% trayectorias',
            color: '#a09b8c',
            font: { size: 11 },
          },
          ticks: {
            color: '#a09b8c',
            font: { size: 10 },
            callback: (val) => `${val}%`,
          },
          grid: { color: 'rgba(200, 155, 60, 0.1)' },
        },
      },
      plugins: {
        legend: {
          display: true,
          position: 'bottom',
          labels: { color: '#f0e6d2', font: { size: 11 } },
        },
        tooltip: {
          backgroundColor: 'rgba(1, 10, 19, 0.96)',
          borderColor: 'rgba(200, 155, 60, 0.65)',
          borderWidth: 1,
          titleColor: '#f0e6d2',
          bodyColor: '#cdfaf6',
          callbacks: {
            label(ctx) {
              const bin = bins[ctx.dataIndex];
              if (!bin) return 'Sin simulaciones exitosas en 1.500 partidas';
              return ` ${bin.pct}% (${bin.count} sims) entre ${bin.min_games} y ${bin.max_games} partidas`;
            },
          },
        },
      },
    },
  });
}
