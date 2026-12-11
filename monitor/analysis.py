from dataclasses import dataclass
from datetime import date

import pandas as pd

from engine import METHODS, SCENARIOS

FIELDS = {
    'user': 'Сотрудник', 'day': 'День модели', 'observed_at': 'Дата и время входа',
    'hour': 'Час входа', 'files': 'Файловые операции', 'failures': 'Ошибки входа',
    'new_device': 'Новое устройство', 'duration': 'Сессия, ч',
}
METRICS = {'precision': 'Точность', 'recall': 'Полнота', 'f1': 'F1-score'}
ERRORS = {'TP': 'Обнаружено (TP)', 'FP': 'Ложные тревоги (FP)',
          'FN': 'Пропуски (FN)', 'TN': 'Верная норма (TN)'}
EVENT_TYPES = {'login': 'Вход', 'files': 'Файловая активность',
               'failures': 'Ошибки входа', 'new_device': 'Новое устройство'}
RISK = {0: 'Низкий', 1: 'Средний', 2: 'Высокий', -1: 'Нет оценки'}
OUTCOMES = {'alert': 'Предупреждения', 'quiet': 'Без предупреждений', 'training': 'Обучающая выборка'}


@dataclass(frozen=True)
class Filters:
    start: date
    end: date
    method: str
    employee: str = ''
    event_type: str | None = None
    scenario: str | None = None
    risk: int | None = None
    outcome: str | None = None


def decorate(events):
    return events.assign(
        observed_at=pd.to_datetime(events.observed_at),
        date=pd.to_datetime(events.observed_at).dt.normalize(),
        risk=events[METHODS].sum(axis=1).clip(upper=2).where(events[METHODS[0]].notna(), -1).astype(int),
        event_key=events.user + '/' + events.day.astype(str),
    )


def between(events, start, end):
    return events.loc[events.date.between(pd.Timestamp(start), pd.Timestamp(end))]


def select(events, filters):
    result = between(events, filters.start, filters.end)
    if filters.employee:
        query = filters.employee.strip().casefold()
        result = result.loc[result.user.str.casefold().str.contains(query, regex=False)]
    if filters.event_type and filters.event_type != 'login':
        result = result.loc[result[filters.event_type].gt(0)]
    if filters.scenario is not None:
        result = result.loc[result.scenario.eq(filters.scenario)]
    if filters.risk is not None:
        result = result.loc[result.risk.eq(filters.risk)]
    if filters.outcome == 'alert':
        result = result.loc[result[filters.method].eq(1)]
    elif filters.outcome == 'quiet':
        result = result.loc[result[filters.method].eq(0)]
    elif filters.outcome == 'training':
        result = result.loc[result[filters.method].isna()]
    return result


def overview(events, method):
    return {
        'employees': events.user.nunique(), 'observations': len(events), 'tested': int(events[method].count()),
        'alerts': int(events[method].eq(1).sum()), 'quiet': int(events[method].eq(0).sum()),
        'alert_users': events.loc[events[method].eq(1), 'user'].nunique(),
    }


def daily(events, method, start, end):
    periods = pd.date_range(start, end)
    return (events.assign(alert=events[method].eq(1)).groupby('date').agg(
        observations=('day', 'size'), alerts=('alert', 'sum'), employees=('user', 'nunique'), files=('files', 'sum'),
    ).reindex(periods, fill_value=0).rename_axis('date').reset_index())


def quality(events):
    test = events.loc[events[METHODS[0]].notna()]
    positives = test.label.eq(1)
    rows = []
    for method in METHODS:
        alerts = test[method].eq(1)
        tp, fp, fn, tn = ((positives & alerts).sum(), (~positives & alerts).sum(),
                          (positives & ~alerts).sum(), (~positives & ~alerts).sum())
        rows.append(dict(method=method, TP=tp, FP=fp, FN=fn, TN=tn, n=len(test),
                         precision=tp / (tp + fp) if tp + fp else 0,
                         recall=tp / (tp + fn) if tp + fn else 0,
                         f1=2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0))
    return pd.DataFrame(rows)


def scenario_quality(events):
    test = events.loc[events[METHODS[0]].notna()]
    rows = []
    for scenario, group in test.groupby('scenario', sort=False):
        counts = group[METHODS].sum().astype(int)
        rows.extend(dict(scenario=scenario, method=method, total=len(group), detected=count,
                         rate=count / len(group), missed=len(group)-count) for method, count in counts.items())
    return pd.DataFrame(rows, columns=['scenario', 'method', 'total', 'detected', 'rate', 'missed'])


def dashboard_summary(events, filters, *, anonymous=False):
    method = filters.method
    counts = overview(events, method)
    by_scenario = events.loc[events[method].eq(1), 'scenario'].map(SCENARIOS).value_counts()
    kinds = [len(events), *(int(events[key].gt(0).sum()) for key in list(EVENT_TYPES)[1:])]
    by_type = pd.DataFrame({'Тип': list(EVENT_TYPES.values()), 'Наблюдения': kinds})
    top = events.groupby('user').files.sum().nlargest(8).rename_axis('Сотрудник').reset_index(name='Операции')
    if anonymous:
        top['Сотрудник'] = [f'Место {i}' for i in range(1, len(top)+1)]
    hours = events.assign(hour_bin=events.hour.astype(int), alert=events[method].eq(1)).groupby('hour_bin').agg(
        observations=('day', 'size'), alerts=('alert', 'sum'),
    ).reindex(range(24), fill_value=0).reset_index()
    return {'counts': counts, 'daily': daily(events, method, filters.start, filters.end),
            'alerts_by_type': by_scenario, 'by_type': by_type, 'quality': quality(events), 'top': top, 'hours': hours}


def employee_table(events, method, employee_ids=()):
    summary = events.assign(alert=events[method].eq(1)).groupby('user').agg(
        count=('day', 'size'), hour=('hour', 'mean'), files=('files', 'mean'), failures=('failures', 'sum'),
        new_device=('new_device', 'sum'), duration=('duration', 'mean'), alerts=('alert', 'sum'), risk=('risk', 'max'),
    )
    existing = {user.casefold() for user in summary.index}
    missing = [user for user in employee_ids if user.casefold() not in existing]
    summary = summary.reindex([*summary.index, *missing])
    for column in ('count', 'failures', 'new_device', 'alerts', 'risk'):
        summary[column] = summary[column].fillna(-1 if column == 'risk' else 0).astype(int)
    return summary.rename_axis('user').reset_index()


def event_table(events, method):
    result = events[list(FIELDS)].copy()
    result['observed_at'] = events.observed_at.dt.strftime('%Y-%m-%d %H:%M:%S')
    facets = [EVENT_TYPES['login']] * len(events)
    for field in ('files', 'failures', 'new_device'):
        facets = [label + (' · ' + EVENT_TYPES[field] if active else '')
                  for label, active in zip(facets, events[field].gt(0), strict=True)]
    result['Тип события'] = 'Суточное наблюдение'
    result['Признаки события'] = facets
    result['new_device'] = events.new_device.map({0: 'Нет', 1: 'Да'})
    result['Анализ'] = events[method].map({1: 'Предупреждение', 0: 'Без предупреждения'}).fillna('Обучение')
    result['Алгоритм'] = method
    result['Оценка отклонения'] = events[f'{method}_score']
    result['Тип в разметке'] = events.scenario.map(SCENARIOS)
    result['Риск'] = events.risk.map(RISK)
    return result.rename(columns=FIELDS)
