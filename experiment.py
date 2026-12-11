import argparse
from pathlib import Path

from engine import METHODS, TRAIN_DAYS, analyze, generate, run, save_database


def run_with_progress(seed):
    print(f'Генерация синтетических данных для seed {seed}…')
    events = generate(seed)
    training = events.day.le(TRAIN_DAYS)
    print(f'  Сотрудников — {events.user.nunique()}, наблюдений — {len(events)}.')
    print(f'  Обучающая выборка — {training.sum()}, тестовая — {(~training).sum()}. '
          f'Внесено аномалий — {events.label.sum()}.')
    print('Построение профилей для Baseline, обучение DBSCAN и LOF. '
          'Затем оценка на тестовой выборке…')
    return events, *analyze(events)


def print_metrics(metrics):
    labels = {
        'precision': 'Точность', 'recall': 'Полнота', 'f1': 'F1-score',
        'TP': 'Обнаружено', 'FP': 'Ложные тревоги', 'FN': 'Пропуски', 'TN': 'Верная норма',
    }
    table = (metrics.set_index('method').loc[METHODS, list(labels)]
             .rename(columns=labels).reset_index(names='Алгоритм'))
    format_percent = '{:.2%}'.format
    for column in ('precision', 'recall', 'f1'):
        table[labels[column]] = table[labels[column]].map(format_percent).str.replace('.', ',', regex=False)
    print(table.to_string(index=False))


def demo():
    _, _, metrics = run_with_progress(42)
    print('\nРезультаты одного эксперимента (seed 42)')
    print_metrics(metrics)


def main():
    root = Path(__file__).resolve().parent
    data = root / 'data'
    reports = root / 'reports'
    data.mkdir(exist_ok=True)
    reports.mkdir(exist_ok=True)

    events, predictions, metrics = run()
    save_database(events, data / 'events.sqlite')
    events.to_csv(data / 'events.csv', index=False)
    predictions.to_csv(reports / 'predictions.csv', index=False)
    metrics.to_csv(reports / 'metrics.csv', index=False)
    print(metrics.to_string(index=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Один эксперимент UEBA с seed 42')
    parser.add_argument('--demo', action='store_true', help='Показать ход эксперимента и метрики в терминале')
    if parser.parse_args().demo:
        demo()
    else:
        main()
