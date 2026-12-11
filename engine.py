import sqlite3
from contextlib import closing

import numpy as np
import pandas as pd
from sklearn.cluster import DBSCAN
from sklearn.metrics import confusion_matrix, f1_score, precision_score, recall_score
from sklearn.neighbors import LocalOutlierFactor, NearestNeighbors

FEATURES = ['hour', 'files', 'failures', 'new_device', 'duration']
METHODS = ['Baseline', 'DBSCAN', 'LOF']
TRAIN_DAYS = 20
SCENARIOS = {
    'night_login': 'Ночной вход',
    'mass_download': 'Массовое скачивание',
    'failed_logins': 'Ошибки входа',
    'new_device': 'Новое устройство',
    'long_session': 'Длительная сессия',
    'combined': 'Комбинированная аномалия',
    'normal': 'Норма',
}


def _normal_events(rng):
    rows = []
    for user in range(1, 101):
        start = rng.uniform(8, 10)
        files = rng.uniform(10, 25)
        for day in range(1, 31):
            rows.append([
                f'User_{user:03}', day,
                round(np.clip(rng.normal(start, .7), 0, 23), 2),
                int(max(0, rng.normal(files, 4))),
                int(rng.poisson(.4)),
                int(rng.random() < .03),
                round(np.clip(rng.normal(7, 1), 1, 12), 2),
                'normal',
            ])
    return pd.DataFrame(rows, columns=['user', 'day', *FEATURES, 'scenario'])


def generate(seed=42):
    rng = np.random.default_rng(seed)
    df = _normal_events(rng)
    ids = rng.choice(df.index[df.day > TRAIN_DAYS], 100, replace=False)
    unchanged_devices = 0
    for i, idx in enumerate(ids):
        scenario = i % 6
        if scenario == 0:
            df.loc[idx, ['hour', 'scenario']] = [rng.uniform(0, 4), 'night_login']
        elif scenario == 1:
            df.loc[idx, ['files', 'scenario']] = [rng.integers(200, 501), 'mass_download']
        elif scenario == 2:
            df.loc[idx, ['failures', 'scenario']] = [rng.integers(10, 31), 'failed_logins']
        elif scenario == 3:
            if df.at[idx, 'new_device'] == 0:
                df.loc[idx, ['new_device', 'scenario']] = [1, 'new_device']
            else:
                unchanged_devices += 1
        elif scenario == 4:
            df.loc[idx, ['duration', 'scenario']] = [rng.uniform(14, 20), 'long_session']
        else:
            df.loc[idx, ['hour', 'files', 'failures', 'duration', 'scenario']] = [
                5.5, 35, 3, 11, 'combined',
            ]

    if unchanged_devices:
        eligible = df.index[(df.day > TRAIN_DAYS) & df.scenario.eq('normal') & df.new_device.eq(0)]
        replacements = rng.choice(eligible, unchanged_devices, replace=False)
        df.loc[replacements, ['new_device', 'scenario']] = [1, 'new_device']

    df['label'] = df.scenario.ne('normal').astype(int)
    return df


def analyze(df):
    train = df[df.day <= TRAIN_DAYS]
    test = df[df.day > TRAIN_DAYS].copy()
    profiles = train.groupby('user')[FEATURES]
    means = profiles.mean()
    min_std = pd.Series([.5, 3, .5, .5, .7], index=FEATURES)
    std = profiles.std().clip(lower=min_std, axis=1)

    def transform(frame):
        return (frame[FEATURES].to_numpy() - means.loc[frame.user].to_numpy()) / std.loc[frame.user].to_numpy()

    x_train = transform(train)
    x_test = transform(test)
    test['Baseline_score'] = np.abs(x_test).max(axis=1)
    test['Baseline'] = test.Baseline_score.gt(3.5).astype(int)

    dbscan = DBSCAN(eps=2.2, min_samples=8).fit(x_train)
    if not len(dbscan.components_):
        raise ValueError('DBSCAN не нашёл ядерных точек в обучающей выборке.')
    core_neighbors = NearestNeighbors(n_neighbors=1).fit(dbscan.components_)
    distances, _ = core_neighbors.kneighbors(x_test)
    test['DBSCAN_score'] = distances[:, 0]
    test['DBSCAN'] = test.DBSCAN_score.gt(dbscan.eps).astype(int)

    lof = LocalOutlierFactor(n_neighbors=20, novelty=True, contamination=.03).fit(x_train)
    test['LOF_score'] = -lof.score_samples(x_test)
    test['LOF'] = (lof.predict(x_test) == -1).astype(int)

    metrics = []
    truth = test.label
    for method in METHODS:
        predictions = test[method]
        tn, fp, fn, tp = confusion_matrix(truth, predictions, labels=[0, 1]).ravel()
        metrics.append(dict(
            method=method,
            precision=precision_score(truth, predictions, zero_division=0),
            recall=recall_score(truth, predictions, zero_division=0),
            f1=f1_score(truth, predictions, zero_division=0),
            TP=int(tp), FP=int(fp), FN=int(fn), TN=int(tn),
        ))
    return test, pd.DataFrame(metrics)


def run(seed=42):
    df = generate(seed)
    return df, *analyze(df)


def save_database(df, path):
    with closing(sqlite3.connect(path)) as con, con:
        df.to_sql('events', con, if_exists='replace', index=False)
