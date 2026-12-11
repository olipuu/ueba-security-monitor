import argparse
from pathlib import Path

import pandas as pd

from engine import METHODS, TRAIN_DAYS, run

SERIES_SEEDS = range(42, 62)
RESULT_DIR = Path(__file__).resolve().parent / 'research_assets'
MEASURES = ['precision', 'recall', 'f1', 'FP', 'FN', 'TP', 'TN']


def collect_runs(*, demo=False):
    run_one = run
    if demo:
        from experiment import run_with_progress

        run_one = run_with_progress
    runs = []
    scenarios = []
    for number, seed in enumerate(SERIES_SEEDS, 1):
        if demo:
            print(f'\nЭксперимент {number:02d}/{len(SERIES_SEEDS)}')
        df, test, metrics = run_one(seed)
        train = df.loc[df.day <= TRAIN_DAYS]
        if (
            df.duplicated(['user', 'day']).any()
            or df.user.nunique() != 100
            or not train.groupby('user').size().eq(20).all()
            or not test.groupby('user').size().eq(10).all()
            or set(train.user) != set(test.user)
            or set(train.day) != set(range(1, 21))
            or set(test.day) != set(range(21, 31))
            or train.label.any()
            or test.label.sum() != 100
            or not (metrics.TP + metrics.FN).eq(100).all()
            or not (metrics.TN + metrics.FP).eq(900).all()
        ):
            raise ValueError(f'Некорректное разбиение или матрица ошибок для seed {seed}.')

        runs.append(metrics.assign(seed=seed))
        for scenario, group in test.groupby('scenario'):
            for method in METHODS:
                scenarios.append(dict(
                    seed=seed, scenario=scenario, method=method,
                    detected=int(group[method].sum()), total=len(group),
                ))
    return pd.concat(runs, ignore_index=True), pd.DataFrame(scenarios)


def main(output=RESULT_DIR, *, demo=False):
    runs, scenario_runs = collect_runs(demo=demo)
    summary = runs.groupby('method')[MEASURES].agg(['mean', 'std', 'min', 'max', 'sum'])
    summary.columns = [f'{metric}_{stat}' for metric, stat in summary.columns]
    summary = summary.drop(columns=['precision_sum', 'recall_sum', 'f1_sum'])

    if demo:
        from experiment import print_metrics

        columns = {f'{name}_mean': name for name in MEASURES[:3]}
        columns.update({f'{name}_sum': name for name in MEASURES[3:]})
        print(f'\nИтоги серии из {len(SERIES_SEEDS)} экспериментов (seed {SERIES_SEEDS[0]}–{SERIES_SEEDS[-1]})')
        print('Точность, полнота и F1-score усреднены по запускам. Числа исходов суммированы по серии.')
        print_metrics(summary[list(columns)].rename(columns=columns).reset_index())
        return

    from research_plots import save_plots

    output.mkdir(parents=True, exist_ok=True)
    scenario_summary = scenario_runs.groupby(['scenario', 'method'], as_index=False)[['detected', 'total']].sum()
    scenario_summary['rate'] = scenario_summary.detected / scenario_summary.total

    runs.to_csv(output / 'validation_runs.csv', index=False)
    summary.to_csv(output / 'validation_summary.csv')
    scenario_runs.to_csv(output / 'scenario_runs.csv', index=False)
    scenario_summary.to_csv(output / 'scenario_summary.csv', index=False)
    save_plots(runs, scenario_summary, output / 'charts')

    print(summary[[f'{name}_mean' for name in MEASURES]].round(4).to_string())
    print(scenario_summary.round(4).to_string(index=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Серия экспериментов UEBA с seed 42–61')
    parser.add_argument('--output', type=Path, default=RESULT_DIR, help='Каталог результатов и графиков')
    parser.add_argument('--demo', action='store_true', help='Показать ход серии и итоговые метрики в терминале')
    args = parser.parse_args()
    main(args.output, demo=args.demo)
