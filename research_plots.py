import matplotlib

matplotlib.use('Agg')

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import PercentFormatter

from engine import METHODS, SCENARIOS

COLORS = {'Baseline': '#35698c', 'DBSCAN': '#15786d', 'LOF': '#a64b29'}


def save_plots(runs, scenarios, output):
    output.mkdir(parents=True, exist_ok=True)
    colors = [COLORS[method] for method in METHODS]
    grouped = runs.groupby('method')
    means = grouped.mean(numeric_only=True).loc[METHODS]
    deviation = grouped.std(numeric_only=True).loc[METHODS]

    fig, axes = plt.subplots(1, 3, figsize=(11, 4), layout='constrained', sharey=True)
    for axis, measure, title in zip(axes, ['precision', 'recall', 'f1'], ['Точность', 'Полнота', 'F1']):
        values = means[measure]
        bars = axis.bar(METHODS, values, yerr=deviation[measure], color=colors, capsize=4)
        axis.bar_label(bars, labels=[f'{value:.2%}'.replace('.', ',') for value in values], padding=5)
        axis.set(title=title, ylim=(0, 1.15), yticks=np.arange(0, 1.01, .25))
        axis.yaxis.set_major_formatter(PercentFormatter(1))
        axis.grid(axis='y', alpha=.25)
        axis.set_axisbelow(True)
    fig.suptitle('Качество обнаружения · 20 запусков, среднее ± стандартное отклонение')
    fig.savefig(output / 'metrics.png', dpi=180)
    plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(9, 4.2), layout='constrained', sharey=True)
    upper = (means[['FP', 'FN']] + 2 * deviation[['FP', 'FN']]).max().max() + 4
    for axis, measure, title in zip(axes, ['FP', 'FN'], ['Ложные тревоги (FP)', 'Пропуски (FN)']):
        values = means[measure]
        bars = axis.bar(METHODS, values, yerr=deviation[measure], color=colors, capsize=4)
        axis.bar_label(bars, labels=[f'{value:.2f}'.replace('.', ',') for value in values], padding=5)
        axis.set(title=title, ylim=(0, upper))
        axis.grid(axis='y', alpha=.25)
        axis.set_axisbelow(True)
    axes[0].set_ylabel('Событий за запуск')
    fig.suptitle('Ошибки обнаружения · 20 запусков, среднее ± стандартное отклонение')
    fig.savefig(output / 'errors.png', dpi=180)
    plt.close(fig)

    anomaly_types = [scenario for scenario in SCENARIOS if scenario != 'normal']
    rates = scenarios.pivot(index='scenario', columns='method', values='rate').loc[anomaly_types]
    fig, axis = plt.subplots(figsize=(11, 6), layout='constrained')
    positions = np.arange(len(anomaly_types))
    for offset, method in enumerate(METHODS):
        values = rates[method]
        bars = axis.barh(positions + (offset - 1) * .23, values, height=.21, color=COLORS[method], label=method)
        axis.bar_label(bars, labels=[f'{value:.1%}'.replace('.', ',') for value in values], padding=4, fontsize=8)
    axis.set_yticks(positions, [SCENARIOS[scenario] for scenario in anomaly_types])
    axis.invert_yaxis()
    axis.xaxis.set_major_formatter(PercentFormatter(1))
    axis.set(xlim=(0, 1.12), xlabel='Доля обнаруженных аномалий по всем 20 запускам')
    axis.set_xticks(np.arange(0, 1.01, .25))
    axis.set_axisbelow(True)
    axis.grid(axis='x', alpha=.25)
    axis.legend(loc='lower center', bbox_to_anchor=(.5, 1), ncols=3, frameon=False)
    fig.suptitle('Обнаружение по типам аномалий')
    fig.savefig(output / 'scenarios.png', dpi=180)
    plt.close(fig)
