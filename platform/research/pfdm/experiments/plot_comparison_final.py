# -*- coding: utf-8 -*-
"""Generate publication-quality comparison experiment figures."""
import json, numpy as np, os
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)

plt.rcParams.update({
    'font.size': 10, 'axes.labelsize': 11, 'axes.titlesize': 12,
    'xtick.labelsize': 9, 'ytick.labelsize': 9, 'legend.fontsize': 8,
    'figure.dpi': 300, 'savefig.dpi': 300, 'savefig.bbox': 'tight',
    'axes.spines.top': False, 'axes.spines.right': False,
})

with open(os.path.join(PROJECT_DIR, 'results', 'comparison', 'all_scenarios_summary.json'), encoding='utf-8') as f:
    data = json.load(f)

scenarios = ['medium', 'high_heterogeneity', 'deadline_tight', 'security_sensitive']
scen_labels = ['Medium', 'High-Hetero', 'Deadline-Tight', 'Security']
algos = ['PFDM-CMOEA', 'MOPSO-CD', 'DRLOS-EMCMO', 'IMTCMO', 'IMTCMO-BS', 'MTDMS']
colors = ['#534AB7', '#0F6E56', '#D85A30', '#378ADD', '#BA7517', '#888780']

hv_means, feas_means, energy_means, risk_means = {}, {}, {}, {}
for algo in algos:
    hv_means[algo] = []
    feas_means[algo] = []
    energy_means[algo] = []
    risk_means[algo] = []
    for scen in scenarios:
        trials = data[scen].get(algo, [])
        hvs, feas, engs, rsks = [], [], [], []
        for trial in trials:
            for rid, item in trial.items():
                hvs.append(item.get('hv', 0))
                fc = item.get('feasible_count', 0)
                ps = item.get('pop_size', 1)
                feas.append(fc / max(1, ps) * 100)
                e = item.get('energy_mean', 0)
                r = item.get('risk_mean', 0)
                if e and not (isinstance(e, float) and np.isnan(e)):
                    engs.append(e * 1000)
                if r and not (isinstance(r, float) and np.isnan(r)):
                    rsks.append(r)
        hv_means[algo].append(np.mean(hvs) if hvs else 0)
        feas_means[algo].append(np.mean(feas) if feas else 0)
        energy_means[algo].append(np.mean(engs) if engs else 0)
        risk_means[algo].append(np.mean(rsks) if rsks else 0)

os.makedirs(os.path.join(PROJECT_DIR, 'figures', 'comparison_final'), exist_ok=True)
x = np.arange(len(scenarios))
w = 0.13

# Fig 1: HV comparison
fig, ax = plt.subplots(figsize=(10, 5))
for i, algo in enumerate(algos):
    offset = (i - 2.5) * w
    bars = ax.bar(x + offset, hv_means[algo], w, label=algo, color=colors[i], edgecolor='white', linewidth=0.5)
    if algo == 'PFDM-CMOEA':
        for j, b in enumerate(bars):
            if scenarios[j] == 'deadline_tight':
                ax.annotate('*', xy=(b.get_x() + b.get_width()/2, b.get_height()),
                           xytext=(0, 3), textcoords='offset points', ha='center', fontsize=14, color='#534AB7', fontweight='bold')
ax.set_ylabel('Hypervolume (HV)')
ax.set_xticks(x)
ax.set_xticklabels(scen_labels)
ax.set_ylim(0, 1.08)
ax.axhline(y=1.0, color='#888780', linewidth=0.5, linestyle='--', alpha=0.5)
ax.legend(loc='upper right', ncol=2, framealpha=0.9)
ax.set_title('HV comparison across scenarios (200 gen, 10 repeats)')
plt.tight_layout()
plt.savefig(os.path.join(PROJECT_DIR, 'figures', 'comparison_final', 'fig1_hv_comparison.png'))
plt.close()
print('fig1 saved')

# Fig 2: Feasibility rate
fig, ax = plt.subplots(figsize=(10, 5))
for i, algo in enumerate(algos):
    offset = (i - 2.5) * w
    ax.bar(x + offset, feas_means[algo], w, label=algo, color=colors[i], edgecolor='white', linewidth=0.5)
ax.set_ylabel('Feasibility rate (%)')
ax.set_xticks(x)
ax.set_xticklabels(scen_labels)
ax.set_ylim(0, 110)
ax.axhline(y=100, color='#888780', linewidth=0.5, linestyle='--', alpha=0.5)
ax.legend(loc='upper right', ncol=2, framealpha=0.9)
ax.set_title('Feasibility rate comparison (higher is better)')
plt.tight_layout()
plt.savefig(os.path.join(PROJECT_DIR, 'figures', 'comparison_final', 'fig2_feasibility.png'))
plt.close()
print('fig2 saved')

# Fig 3: Energy comparison
fig, ax = plt.subplots(figsize=(10, 5))
for i, algo in enumerate(algos):
    offset = (i - 2.5) * w
    ax.bar(x + offset, energy_means[algo], w, label=algo, color=colors[i], edgecolor='white', linewidth=0.5)
ax.set_ylabel('Energy consumption (mJ)')
ax.set_xticks(x)
ax.set_xticklabels(scen_labels)
ax.legend(loc='upper left', ncol=2, framealpha=0.9)
ax.set_title('Energy consumption comparison (lower is better)')
plt.tight_layout()
plt.savefig(os.path.join(PROJECT_DIR, 'figures', 'comparison_final', 'fig3_energy.png'))
plt.close()
print('fig3 saved')

# Fig 4: Risk comparison
fig, ax = plt.subplots(figsize=(10, 5))
for i, algo in enumerate(algos):
    offset = (i - 2.5) * w
    ax.bar(x + offset, risk_means[algo], w, label=algo, color=colors[i], edgecolor='white', linewidth=0.5)
ax.set_ylabel('Security risk')
ax.set_xticks(x)
ax.set_xticklabels(scen_labels)
ax.legend(loc='upper right', ncol=2, framealpha=0.9)
ax.set_title('Security risk comparison (lower is better)')
plt.tight_layout()
plt.savefig(os.path.join(PROJECT_DIR, 'figures', 'comparison_final', 'fig4_risk.png'))
plt.close()
print('fig4 saved')

# Fig 5: Radar chart
fig, axes = plt.subplots(1, 4, figsize=(16, 4.5), subplot_kw=dict(projection='polar'))
metrics_names = ['HV', 'Feasibility', '1/Energy', '1/Risk']
for si, scen in enumerate(scenarios):
    ax = axes[si]
    angles = np.linspace(0, 2*np.pi, len(metrics_names), endpoint=False).tolist()
    angles += angles[:1]
    all_eng = [energy_means[a][si] for a in algos]
    all_risk = [risk_means[a][si] for a in algos]
    max_eng = max(all_eng) if all_eng else 1
    max_risk = max(all_risk) if all_risk else 1
    for ai, algo in enumerate(algos):
        hv_n = hv_means[algo][si]
        feas_n = feas_means[algo][si] / 100
        eng_n = (1 - energy_means[algo][si] / max_eng) if max_eng > 0 else 0
        risk_n = (1 - risk_means[algo][si] / max_risk) if max_risk > 0 else 0
        vals = [hv_n, feas_n, eng_n, risk_n]
        vals += vals[:1]
        ax.plot(angles, vals, color=colors[ai], linewidth=1.5, label=algo if si == 0 else '')
        ax.fill(angles, vals, color=colors[ai], alpha=0.08)
    ax.set_xticks(angles[:-1])
    ax.set_xticklabels(metrics_names, fontsize=8)
    ax.set_title(scen_labels[si], fontsize=11, pad=15)
    ax.set_ylim(0, 1.15)
axes[0].legend(loc='lower left', bbox_to_anchor=(-0.3, -0.15), ncol=3, fontsize=8)
fig.suptitle('Multi-objective trade-off radar (normalized, higher=better)', fontsize=13, y=1.02)
plt.tight_layout()
plt.savefig(os.path.join(PROJECT_DIR, 'figures', 'comparison_final', 'fig5_radar.png'))
plt.close()
print('fig5 saved')

# Fig 6: deadline_tight zoom-in
fig, ax = plt.subplots(figsize=(8, 5))
dt_hvs = [hv_means[a][2] for a in algos]
dt_feas = [feas_means[a][2] for a in algos]
x2 = np.arange(len(algos))
bars = ax.bar(x2, dt_hvs, 0.5, color=colors, edgecolor='white', linewidth=0.5)
for i, (b, f) in enumerate(zip(bars, dt_feas)):
    label = str(round(f)) + '%'
    ax.text(b.get_x() + b.get_width()/2, b.get_height() + 0.02, label, ha='center', fontsize=9, color='#444441')
ax.set_ylabel('HV')
ax.set_xticks(x2)
ax.set_xticklabels(algos, rotation=30, ha='right')
ax.set_title('deadline_tight: PFDM-CMOEA is the only 100% feasible algorithm')
ax.set_ylim(0, 1.1)
plt.tight_layout()
plt.savefig(os.path.join(PROJECT_DIR, 'figures', 'comparison_final', 'fig6_deadline_tight_zoom.png'))
plt.close()
print('fig6 saved')

print('All 6 figures saved to figures/comparison_final/')
