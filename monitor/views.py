from datetime import timedelta
from hashlib import sha256
from html import escape

import altair as alt
import pandas as pd
import streamlit as st

from engine import METHODS, SCENARIOS, TRAIN_DAYS
from monitor.analysis import (ERRORS, FIELDS, METRICS, RISK, between, daily, employee_table,
                              event_table, overview, quality, scenario_quality)
from validate import RESULT_DIR, SERIES_SEEDS

TEAL = '#4bd9bf'
AMBER = '#ffba78'
BLUE = '#88aaff'
TEXT = '#cbd7eb'
METHOD_COLORS = [BLUE, TEAL, AMBER]
RISK_HELP = ('Риск записи определяется согласованностью методов. Низкий — 0 предупреждений, средний — 1, '
             'высокий — 2 или 3. Для обучающих записей оценки нет. Риск сотрудника равен максимальному '
             'уровню его отфильтрованных записей. Это сигнал к проверке.')
FEATURE_LABELS = {**FIELDS, 'new_device': 'Признак нового устройства'}


def number(value):
    return f'{value:,}'.replace(',', '\u202f')


def metrics_strip(items):
    cards = ''.join(f'<div class="ueba-metric {kind}"><span class="label">{escape(label)}</span>'
                    f'<span class="value">{escape(str(value))}</span></div>' for label, value, kind in items)
    st.html(f'<div class="ueba-metrics">{cards}</div>')


def table(frame, **kwargs):
    st.dataframe(frame, hide_index=True, width='stretch', **kwargs)


def chart(source, height=235):
    styled = source.properties(height=height).configure(
        background='transparent', font='Segoe UI',
    ).configure_view(stroke=None).configure_axis(
        domainColor='#455774', gridColor='#263247', tickColor='#455774',
        labelColor=TEXT, titleColor=TEXT, labelFontSize=11, titleFontSize=12, titleFontWeight=500,
    ).configure_legend(labelColor=TEXT, titleColor=TEXT, orient='top')
    st.altair_chart(styled, width='stretch', theme=None)


def date_axis():
    return alt.X('date:T', title=None, axis=alt.Axis(format='%d.%m', tickCount=6, labelOverlap=True))


def activity_chart(data, field, title, *, color=TEAL, bars=False):
    base = alt.Chart(data).encode(
        x=date_axis(), y=alt.Y(f'{field}:Q', title=title, scale=alt.Scale(zero=True)),
        tooltip=[alt.Tooltip('date:T', title='Дата', format='%d.%m.%Y'), alt.Tooltip(f'{field}:Q', title=title)],
    )
    visual = (base.mark_bar(color=color, cornerRadiusTopLeft=2, cornerRadiusTopRight=2) if bars else
              base.mark_area(color=color, opacity=.12) + base.mark_line(color=color, strokeWidth=2.3, point=True))
    chart(visual)


def horizontal(data, category, value, *, color=TEAL, percent=False, height=225):
    chart(alt.Chart(data).mark_bar(color=color, cornerRadiusEnd=3).encode(
        y=alt.Y(f'{category}:N', title=None, sort='-x', axis=alt.Axis(labelLimit=165)),
        x=alt.X(f'{value}:Q', title=None, axis=alt.Axis(format='.0%' if percent else 'd'),
                scale=alt.Scale(domain=[0, 1]) if percent else alt.Scale(zero=True)),
        tooltip=[alt.Tooltip(category), alt.Tooltip(value, format='.2%' if percent else ',d')],
    ), height)


def comparison_table(result):
    formatted = result[['method', *METRICS, *ERRORS]].rename(columns={'method': 'Алгоритм', **METRICS, **ERRORS})
    for label in METRICS.values():
        formatted[label] = formatted[label].map(lambda x: f'{x:.2%}'.replace('.', ','))
    table(formatted)


def quality_chart(result):
    long = result.melt('method', value_vars=list(METRICS), var_name='Метрика', value_name='Доля')
    long['Метрика'] = long['Метрика'].map(METRICS)
    chart(alt.Chart(long).mark_bar(cornerRadiusTopLeft=2, cornerRadiusTopRight=2).encode(
        x=alt.X('Метрика:N', title=None, sort=list(METRICS.values()), axis=alt.Axis(labelAngle=0)),
        xOffset=alt.XOffset('method:N', sort=METHODS),
        y=alt.Y('Доля:Q', title=None, scale=alt.Scale(domain=[0, 1]), axis=alt.Axis(format='.0%', tickCount=5)),
        color=alt.Color('method:N', title=None, scale=alt.Scale(domain=METHODS, range=METHOD_COLORS)),
        tooltip=[alt.Tooltip('method:N', title='Алгоритм'), 'Метрика', alt.Tooltip('Доля:Q', format='.2%')],
    ), 200)


def dashboard(summary, filters):
    method = filters.method
    counts = summary['counts']
    metrics_strip([(label, number(counts[key]), kind) for key, label, kind in (
        ('employees', 'Сотрудники', ''), ('observations', 'Все наблюдения', ''),
        ('tested', 'Проверено', 'accent'), ('alerts', 'Предупреждения', 'alert'),
        ('quiet', 'Без предупреждения', ''), ('alert_users', 'Сотрудники с тревогами', 'alert'),
    )])
    if not counts['observations']:
        st.info('За выбранный период с этими фильтрами наблюдений нет.')
        return
    trend = summary['daily']
    left, right = st.columns([1.55, 1], gap='medium')
    with left, st.container(border=True):
        st.subheader('Динамика активности')
        if st.toggle('По часам входа', key='dashboard_hours'):
            hourly = summary['hours'].melt('hour_bin', var_name='series', value_name='count')
            hourly['series'] = hourly.series.map({'observations': 'Все наблюдения', 'alerts': 'Предупреждения'})
            st.caption(f'Суточные записи по часу входа · {method}')
            chart(alt.Chart(hourly).mark_bar(cornerRadiusTopLeft=2, cornerRadiusTopRight=2).encode(
                x=alt.X('hour_bin:O', title='Час входа', axis=alt.Axis(labelAngle=0, labelOverlap=True)),
                xOffset='series:N', y=alt.Y('count:Q', title='Наблюдения'),
                color=alt.Color('series:N', title=None, scale=alt.Scale(range=[TEAL, AMBER])),
                tooltip=[alt.Tooltip('hour_bin:O', title='Час входа'), alt.Tooltip('series:N', title='Ряд'),
                         alt.Tooltip('count:Q', title='Наблюдения')]))
        else:
            st.caption('Суммарные файловые операции сотрудников по дням')
            activity_chart(trend, 'files', 'Файловые операции')
    with right, st.container(border=True):
        st.subheader('Предупреждения по дням')
        st.caption(f'{method} · только тестовые наблюдения')
        activity_chart(trend, 'alerts', 'Предупреждения', color=AMBER, bars=True)
    left, right = st.columns(2, gap='medium')
    with left, st.container(border=True):
        st.subheader('Типы предупреждений')
        st.caption('По разметке внесённых сценариев. Норма означает ложную тревогу.')
        by_scenario = summary['alerts_by_type']
        if by_scenario.empty:
            st.info('В этой выборке предупреждений нет.')
        else:
            horizontal(by_scenario.rename_axis('Сценарий').reset_index(name='Предупреждения'),
                       'Сценарий', 'Предупреждения', color=AMBER)
    with right, st.container(border=True):
        st.subheader('События по признакам')
        st.caption('Одно суточное наблюдение может входить в несколько категорий.')
        horizontal(summary['by_type'], 'Тип', 'Наблюдения')
    left, right = st.columns(2, gap='medium')
    with left, st.container(border=True):
        st.subheader('Сравнение алгоритмов')
        result = summary['quality']
        if counts['tested']:
            st.caption('Точность, полнота и F1-score на тестовых наблюдениях выбранного периода.')
            quality_chart(result)
            comparison_table(result)
        else:
            st.info('Выберите период с тестовыми наблюдениями, чтобы сравнить методы.')
    with right, st.container(border=True):
        st.subheader('Лидеры по файловым операциям')
        st.caption('Суммарные операции за выбранный период.')
        horizontal(summary['top'], 'Сотрудник', 'Операции', color=BLUE)


def show_event(row):
    st.markdown(f"**{row.user}** · {row.observed_at:%d.%m.%Y %H:%M:%S}")
    st.caption(f'Суточное наблюдение · день модели {row.day} · сценарий «{SCENARIOS[row.scenario]}»')
    facts = pd.DataFrame({'Показатель': ['Час входа', 'Файловые операции', 'Ошибки входа', 'Новое устройство', 'Сессия, ч'],
                          'Значение': [f'{row.hour:.2f}', str(row.files), str(row.failures),
                                       'Да' if row.new_device else 'Нет', f'{row.duration:.2f}']})
    st.caption(f'Риск записи — {RISK[row.risk].lower()}')
    left, right = st.columns(2, gap='medium')
    with left:
        table(facts)
    with right:
        result = []
        for method in METHODS:
            flag = row[method]
            score = row[f'{method}_score']
            result.append({'Алгоритм': method, 'Анализ': 'Обучение' if pd.isna(flag) else
                           'Предупреждение' if flag else 'Без предупреждения', 'Отклонение': score})
        table(pd.DataFrame(result), column_config={'Отклонение': st.column_config.NumberColumn(format='%.4f')})


def downloads(store, token, events, listing, method, seed):
    # Bind the preparation step to the exact row order and filter result.
    selection = sha256('|'.join(events.event_key).encode()).hexdigest()[:16]
    key = f'{seed}_{method}_{selection}'

    def csv():
        return store.export(token, f'CSV журнала · seed {seed} · {method} · {len(listing)} строк',
                            listing.to_csv(index=False).encode('utf-8-sig'))

    def alert_json():
        alerts = events[events[method].eq(1)].sort_values([f'{method}_score', 'day', 'user'],
                                                          ascending=[False, True, True])
        exported = alerts[['user', 'day', 'hour', 'files', 'failures', 'new_device', 'duration', f'{method}_score']]
        payload = exported.assign(method=method).to_json(orient='records', force_ascii=False, indent=2)
        return store.export(token, f'JSON предупреждений · seed {seed} · {method} · {len(alerts)} строк', payload)

    left, right = st.columns([1, 1])
    with left:
        export_button('csv_log', key, 'Подготовить CSV событий', 'Скачать отфильтрованные события (CSV)',
                      csv, f'ueba_{seed}_{method}.csv', 'text/csv')
    with right:
        export_button('json_log', key, 'Подготовить JSON предупреждений', 'Скачать предупреждения (JSON)',
                      alert_json, 'alerts.json', 'application/json', disabled=not events[method].eq(1).any())


def export_button(kind, selection, prepare, label, generate, filename, mime, *, disabled=False):
    ready = f'ready_{kind}'
    if st.session_state.get(ready) == selection and not disabled:
        st.download_button(label, generate, file_name=filename, mime=mime, on_click='ignore', key=f'{kind}_{selection}')
    elif st.button(prepare, key=f'prepare_{kind}', disabled=disabled):
        st.session_state[ready] = selection
        st.rerun()


def event_log(store, token, events, filters, seed):
    st.caption('Одна строка — суточное наблюдение. Разметка отражает внесённый сценарий, а результат анализа — прогноз.')
    sort = st.selectbox('Сортировка', ['Сначала новые', 'Сначала ранние', 'Наибольшее отклонение'], key='event_sort')
    if events.empty:
        st.info('События по выбранным фильтрам не найдены.')
        return
    if sort == 'Наибольшее отклонение':
        events = events.sort_values([f'{filters.method}_score', 'event_key'], ascending=[False, True])
    else:
        events = events.sort_values(['observed_at', 'user'], ascending=[sort == 'Сначала ранние', True])
    listing = event_table(events, filters.method)
    st.caption(f'Записей в выборке — {number(len(events))}')
    columns = ['Дата и время входа', 'Сотрудник', 'Анализ', 'Алгоритм', 'Оценка отклонения', 'Риск',
               'Тип в разметке', 'Тип события', 'Признаки события', 'Файловые операции', 'Ошибки входа',
               'Новое устройство', 'Сессия, ч', 'Час входа', 'День модели']
    table(listing, column_order=columns, height=410,
          column_config={'Оценка отклонения': st.column_config.NumberColumn(format='%.4f')})
    indexed = events.set_index('event_key')
    labels = (indexed.observed_at.dt.strftime('%d.%m.%Y %H:%M:%S') + ' · ' + indexed.user).to_dict()
    event = st.selectbox('Открыть событие', list(labels), format_func=labels.__getitem__, index=None,
                         placeholder='Найдите запись по дате, времени или сотруднику')
    downloads(store, token, events, listing, filters.method, seed)
    if event:
        with st.container(border=True):
            st.subheader('Подробности события')
            show_event(indexed.loc[event])


def employee_page(full, events, filters, catalog):
    ordinary = not (filters.risk is not None or filters.outcome or filters.scenario is not None or filters.event_type)
    registered = [u for u in catalog if filters.employee.strip().casefold() in u.casefold()] if ordinary else []
    roster = employee_table(events, filters.method, registered)
    if roster.empty:
        st.info('Сотрудники по выбранным фильтрам не найдены.')
        return
    roster = roster.sort_values(['risk', 'alerts', 'user'], ascending=[False, False, True])
    presentation = roster.assign(risk=roster.risk.map(RISK)).rename(columns={**FIELDS, 'count': 'Наблюдения',
        'hour': 'Средний час входа', 'files': 'Файловых операций в среднем', 'duration': 'Средняя сессия, ч',
        'new_device': 'Дней с новым устройством', 'alerts': 'Предупреждения', 'risk': 'Риск'})
    st.caption(f'{number(len(roster))} сотрудников · предупреждения по методу {filters.method}')
    table(presentation, height=245, column_config={name: st.column_config.NumberColumn(format='%.2f') for name in (
        'Средний час входа', 'Файловых операций в среднем', 'Средняя сессия, ч')})
    user = st.selectbox('Открыть карточку сотрудника', roster.user, index=None, placeholder='Выберите сотрудника')
    if user is None:
        return
    selected = events.loc[events.user.str.casefold().eq(user.casefold())]
    profile = full.loc[full.user.str.casefold().eq(user.casefold()) & full.day.le(TRAIN_DAYS)]
    row = roster.loc[roster.user.eq(user)].iloc[0]
    st.subheader(user)
    metrics_strip([
        ('Наблюдения', number(row['count']), ''), ('Ошибки входа', number(row.failures), ''),
        ('Предупреждения', number(row.alerts), 'alert'), ('Уровень риска', RISK[row.risk], 'accent'),
    ])
    st.caption(RISK_HELP)
    if selected.empty:
        st.info('В выбранном эксперименте и периоде у сотрудника нет наблюдений.')
        return
    st.caption('Модель содержит только признак нового устройства. Список устройств и их идентификаторы недоступны.')
    metrics_strip([
        ('Средний час входа', f'{row.hour:.2f}', ''), ('Файлов в среднем', f'{row.files:.2f}', ''),
        ('Средняя сессия, ч', f'{row.duration:.2f}', ''), ('Дней с новым устройством', number(row.new_device), ''),
    ])
    feature = st.selectbox('Показатель истории', ['hour', 'files', 'failures', 'new_device', 'duration'],
                           index=1, format_func=FEATURE_LABELS.__getitem__)
    with st.container(border=True):
        st.subheader('История и индивидуальный профиль')
        base = alt.Chart(selected).mark_line(point=True, color=TEAL).encode(
            x=date_axis(), y=alt.Y(f'{feature}:Q', title=FEATURE_LABELS[feature]),
            tooltip=[alt.Tooltip('date:T', title='Дата', format='%d.%m.%Y'), alt.Tooltip(feature, title=FEATURE_LABELS[feature])],
        )
        if not profile.empty:
            mean = profile[feature].mean()
            line = alt.Chart(pd.DataFrame({'mean': [mean]})).mark_rule(color=AMBER, strokeDash=[6, 4]).encode(y='mean:Q')
            base += line
            st.caption(f'Пунктир — среднее сотрудника за первые {TRAIN_DAYS} дней ({mean:.2f}).')
            last = selected.sort_values('observed_at').iloc[-1]
            feature_names = ['hour', 'files', 'failures', 'new_device', 'duration']
            means = profile[feature_names].mean()
            change = pd.DataFrame({'Показатель': [FEATURE_LABELS[name] for name in feature_names],
                                   'Профиль': means.to_numpy(), 'Последнее наблюдение': last[feature_names].astype(float).to_numpy(),
                                   'Разница': (last[feature_names].astype(float) - means).to_numpy()}).round(2)
        chart(base)
        if not profile.empty:
            table(change)
            with st.expander('Обучающие наблюдения профиля'):
                table(profile[['day', 'hour', 'files', 'failures', 'new_device', 'duration']].rename(columns=FIELDS))
    st.subheader('Обнаружение тремя методами')
    tested = int(selected[filters.method].count())
    st.caption(f'Проверено {tested} наблюдений. Ниже приведено число предупреждений каждого метода.')
    table(pd.DataFrame({'Алгоритм': METHODS, 'Предупреждения': [int(selected[m].eq(1).sum()) for m in METHODS]}))
    st.subheader('Временная шкала событий')
    timeline = selected.sort_values('observed_at', ascending=False)
    if st.checkbox(f'Только предупреждения {filters.method}', key=f'employee_alerts_{user}'):
        timeline = timeline.loc[timeline[filters.method].eq(1)]
    marked = event_table(timeline, filters.method)
    for method in METHODS:
        marked[method] = timeline[method].map({1: 'Тревога', 0: 'Без тревоги'}).fillna('Обучение')
    table(marked, height=320, column_order=['Дата и время входа', 'Риск', *METHODS, 'Тип в разметке',
                                           'Файловые операции', 'Ошибки входа', 'Сессия, ч'])


def period_widget(label, first, last, value, key):
    period = st.date_input(label, value, min_value=first, max_value=last, format='DD.MM.YYYY', key=key)
    return period if period and len(period) == 2 else None


def history_page(events, filters, bounds, seed):
    first, last = bounds
    middle = min(last, first + timedelta(days=TRAIN_DAYS-1))
    st.caption('Сравнение внутри одного эксперимента. Остальные фильтры журнала применяются к обоим периодам.')
    left, right = st.columns(2, gap='medium')
    with left:
        a = period_widget('Период А', first, last, (first, middle), f'history_a_{seed}')
    with right:
        b = period_widget('Период Б', first, last, (min(last, middle+timedelta(days=1)), last), f'history_b_{seed}')
    if a is None or b is None:
        st.info('Выберите начало и конец обоих периодов.')
        return
    users = sorted(events.user.unique())
    user = st.selectbox('Сотрудник для сравнения', [None, *users], format_func=lambda u: u or 'Все сотрудники')
    if user:
        events = events.loc[events.user.eq(user)]
    left_rows, right_rows = between(events, *a), between(events, *b)
    summaries = [overview(frame, filters.method) for frame in (left_rows, right_rows)]
    compare = []
    for (key, label) in [('employees', 'Сотрудники'), ('observations', 'Наблюдения'), ('tested', 'Проверено'),
                         ('alerts', 'Предупреждения')]:
        v1, v2 = (data[key] for data in summaries)
        compare.append((label, v1, v2, v2-v1))
    for field, label in [('files', 'Файловые операции'), ('failures', 'Ошибки входа')]:
        v1, v2 = (int(frame[field].sum()) for frame in (left_rows, right_rows))
        compare.append((label, v1, v2, v2-v1))
    table(pd.DataFrame(compare, columns=['Показатель', 'Период А', 'Период Б', 'Б − А']))
    comparison = []
    for label, period, rows in [('А', a, left_rows), ('Б', b, right_rows)]:
        trend = daily(rows, filters.method, *period)
        comparison.append(trend.assign(Период=label, День=range(1, len(trend)+1)))
    merged = pd.concat(comparison, ignore_index=True)
    field = st.selectbox('Динамика по периодам', ['observations', 'alerts', 'files'], format_func={
        'observations': 'Наблюдения', 'alerts': 'Предупреждения', 'files': 'Файловые операции'}.__getitem__)
    chart(alt.Chart(merged).mark_line(point=True).encode(
        x=alt.X('День:Q', title='День внутри периода'), y=alt.Y(f'{field}:Q', title=None),
        color=alt.Color('Период:N', scale=alt.Scale(range=[BLUE, TEAL])),
        tooltip=['Период', alt.Tooltip('date:T', title='Дата', format='%d.%m.%Y'), alt.Tooltip(f'{field}:Q', title='Количество')],
    ))
    st.subheader('Наблюдения по периодам')
    tabs = st.tabs(['Период А', 'Период Б'])
    for tab, frame in zip(tabs, (left_rows, right_rows), strict=True):
        with tab:
            table(event_table(frame.sort_values('observed_at', ascending=False), filters.method), height=250)


def analytics(store, token, full, selected, filters, seed):
    current, series, group = st.tabs(['Текущий эксперимент', 'Серия из 20 запусков', 'Сотрудник и группа'])
    with current:
        result = quality(selected)
        tested = result.n.iloc[0]
        st.caption(f'Seed {seed} · {number(int(tested))} тестовых записей после применения фильтров. Источник — сохранённые прогнозы и синтетическая разметка.')
        if tested:
            quality_chart(result)
            comparison_table(result)
            errors = result.melt('method', value_vars=['FP', 'FN'], var_name='Исход', value_name='Количество')
            errors['Исход'] = errors['Исход'].map(ERRORS)
            left, right = st.columns(2, gap='medium')
            with left, st.container(border=True):
                st.subheader('Ложные тревоги и пропуски')
                chart(alt.Chart(errors).mark_bar().encode(
                    x=alt.X('method:N', title=None, sort=METHODS, axis=alt.Axis(labelAngle=0)), xOffset='Исход:N',
                    y='Количество:Q', color=alt.Color('Исход:N', scale=alt.Scale(range=[AMBER, BLUE])),
                    tooltip=[alt.Tooltip('method:N', title='Алгоритм'), 'Исход', 'Количество']))
            with right, st.container(border=True):
                st.subheader('Матрица ошибок')
                method = st.selectbox('Алгоритм матрицы', METHODS, index=METHODS.index(filters.method))
                values = result.set_index('method').loc[method]
                matrix = pd.DataFrame([['Аномалия', values.TP, values.FN], ['Норма', values.FP, values.TN]],
                                      columns=['Разметка', 'Предупреждение', 'Без предупреждения'])
                for column in matrix.columns[1:]:
                    matrix[column] = matrix[column].astype(int)
                table(matrix)
            st.subheader('Качество по сценариям')
            scenarios = scenario_quality(selected)
            show_scenarios(scenarios)
        else:
            st.info('В текущей выборке нет тестовых данных. Расширьте период или снимите фильтры.')
    with series:
        st.caption(f'Архивная воспроизводимая серия seed {SERIES_SEEDS[0]}–{SERIES_SEEDS[-1]}. Общие фильтры к ней не применяются.')
        try:
            series_path = RESULT_DIR / 'validation_runs.csv'
            archived = pd.read_csv(series_path)
            scenario_archive = pd.read_csv(RESULT_DIR / 'scenario_runs.csv')
        except (OSError, ValueError):
            st.warning('Файлы проверенной серии недоступны. Восстановите research_assets или пересчитайте серию через validate.py.')
        else:
            observation = st.selectbox('Запуск архивной серии', [None, *SERIES_SEEDS],
                                       format_func=lambda s: 'Все 20 запусков' if s is None else f'Seed {s}')
            subset = archived if observation is None else archived.loc[archived.seed.eq(observation)]
            scenarios = scenario_archive if observation is None else scenario_archive.loc[scenario_archive.seed.eq(observation)]
            means = subset.groupby('method')[list(METRICS)].mean()
            sums = subset.groupby('method')[list(ERRORS)].sum()
            st.caption('Доли усреднены по запускам. Числа исходов суммированы.')
            comparison_table(means.join(sums).reindex(METHODS).reset_index())
            display = st.selectbox('Показатель динамики', list(METRICS), index=2, format_func=METRICS.__getitem__)
            chart(alt.Chart(archived).mark_line(point=True).encode(
                x=alt.X('seed:Q', title='Seed', scale=alt.Scale(zero=False), axis=alt.Axis(format='d', tickMinStep=1)),
                y=alt.Y(f'{display}:Q', title=METRICS[display], axis=alt.Axis(format='.0%'), scale=alt.Scale(domain=[0, 1])),
                color=alt.Color('method:N', title='Алгоритм', scale=alt.Scale(domain=METHODS, range=METHOD_COLORS)),
                tooltip=['seed', alt.Tooltip('method:N', title='Алгоритм'), alt.Tooltip(display, title=METRICS[display], format='.2%')]))
            aggregate = scenarios.groupby(['scenario', 'method'], as_index=False)[['detected', 'total']].sum()
            aggregate['missed'] = aggregate.total - aggregate.detected
            aggregate['rate'] = aggregate.detected / aggregate.total
            show_scenarios(aggregate)
            export_button('csv_series', '20', 'Подготовить CSV архивной серии', 'Скачать таблицу архивной серии (CSV)',
                          lambda: store.export(token, 'CSV архивной серии · 20 запусков', series_path.read_bytes()),
                          'validation_runs.csv', 'text/csv')
    with group:
        users = sorted(selected.user.unique())
        if not users:
            st.info('В выборке нет сотрудников.')
            return
        user = st.selectbox('Сотрудник', users, key='analytics_user')
        fields = ['hour', 'files', 'failures', 'new_device', 'duration']
        baseline = full.loc[full.day.le(TRAIN_DAYS)]
        profile = baseline.loc[baseline.user.eq(user)]
        others = selected.loc[selected.user.ne(user)]
        profile_averages = pd.DataFrame({'Признак': [FEATURE_LABELS[name] for name in fields],
                                         'Профиль сотрудника': profile[fields].mean().to_numpy(),
                                         'Профиль остальных': baseline.loc[baseline.user.ne(user), fields].mean().to_numpy(),
                                         'Сотрудник за период': selected.loc[selected.user.eq(user), fields].mean().to_numpy(),
                                         'Остальные за период': others[fields].mean().to_numpy()})
        st.caption(f'Профили построены по дням 1–{TRAIN_DAYS} того же эксперимента. Сравнение за период учитывает общие фильтры.')
        table(profile_averages.round(3))
        field = st.selectbox('Показатель для сравнения', fields, index=1, format_func=FEATURE_LABELS.__getitem__)
        trend = (selected.assign(Группа=selected.user.eq(user).map({True: user, False: 'Остальные'}))
                 .groupby(['date', 'Группа'], as_index=False)[field].mean())
        chart(alt.Chart(trend).mark_line(point=True).encode(
            x=date_axis(), y=alt.Y(f'{field}:Q', title=FEATURE_LABELS[field]),
            color=alt.Color('Группа:N', scale=alt.Scale(domain=[user, 'Остальные'], range=[TEAL, BLUE])),
            tooltip=['Группа', alt.Tooltip('date:T', title='Дата', format='%d.%m.%Y'),
                     alt.Tooltip(f'{field}:Q', title=FEATURE_LABELS[field], format='.2f')],
        ))


def show_scenarios(scenarios):
    anomalous = scenarios.loc[scenarios.scenario.ne('normal')]
    if not anomalous.empty:
        worst = anomalous.sort_values(['rate', 'scenario', 'method']).iloc[0]
        rate = f'{worst.rate:.2%}'.replace('.', ',')
        st.caption(f'Минимальная доля обнаружения — «{SCENARIOS[worst.scenario]}», {worst.method}: '
                   f'{worst.detected} из {worst.total} ({rate}).')
    formatted = scenarios.assign(scenario=scenarios.scenario.map(SCENARIOS),
                                 rate=scenarios.rate.map(lambda p: f'{p:.2%}'.replace('.', ',')))
    table(formatted.rename(columns={'scenario': 'Разметка', 'method': 'Алгоритм', 'total': 'Всего',
                                    'detected': 'Предупреждения', 'rate': 'Доля предупреждений', 'missed': 'Без тревоги'}))
    st.caption('Для нормы доля предупреждений показывает ложные тревоги. Для внесённых аномалий — полноту по сценарию.')
