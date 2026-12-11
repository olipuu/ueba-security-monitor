import unittest

import numpy as np
import pandas as pd
from scipy.spatial.distance import cdist

from engine import FEATURES, METHODS, _normal_events, analyze, generate, run


class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.events, cls.test, cls.metrics = run(42)
        profiles = cls.events.loc[cls.events.day.le(20)].groupby('user')[FEATURES]
        mean = profiles.mean()
        scale = np.maximum(profiles.std(), [.5, 3, .5, .5, .7])
        train = cls.events.loc[cls.events.day.le(20)]
        cls.x = (train[FEATURES].to_numpy() - mean.loc[train.user].to_numpy()) / scale.loc[train.user].to_numpy()
        cls.y = (cls.test[FEATURES].to_numpy() - mean.loc[cls.test.user].to_numpy()) / scale.loc[cls.test.user].to_numpy()

    def test_baseline_against_formula(self):
        score = np.abs(self.y).max(axis=1)
        np.testing.assert_allclose(self.test.Baseline_score, score)
        np.testing.assert_array_equal(self.test.Baseline, score > 3.5)

    def test_dbscan_against_pairwise_distances(self):
        core = (cdist(self.x, self.x) <= 2.2).sum(axis=1) >= 8
        self.assertTrue(core.any())
        score = cdist(self.y, self.x[core]).min(axis=1)
        np.testing.assert_allclose(self.test.DBSCAN_score, score, atol=1e-12)
        np.testing.assert_array_equal(self.test.DBSCAN, score > 2.2)

    def test_lof_against_reachability_density(self):
        k = 20
        train_dist = cdist(self.x, self.x)
        np.fill_diagonal(train_dist, np.inf)
        neighbors = train_dist.argsort(axis=1)[:, :k]
        distances = np.take_along_axis(train_dist, neighbors, axis=1)
        k_distance = distances[:, -1]
        reachability = np.maximum(distances, k_distance[neighbors])
        density = 1 / (reachability.mean(axis=1) + 1e-10)
        train_scores = (density[neighbors] / density[:, None]).mean(axis=1)
        threshold = -np.percentile(-train_scores, 3)

        test_dist = cdist(self.y, self.x)
        neighbors = test_dist.argsort(axis=1)[:, :k]
        distances = np.take_along_axis(test_dist, neighbors, axis=1)
        reachability = np.maximum(distances, k_distance[neighbors])
        test_density = 1 / (reachability.mean(axis=1) + 1e-10)
        score = (density[neighbors] / test_density[:, None]).mean(axis=1)
        np.testing.assert_allclose(self.test.LOF_score, score, rtol=1e-10)
        np.testing.assert_array_equal(self.test.LOF, score > threshold)

    def test_unrelated_test_rows_and_labels_do_not_change_predictions(self):
        train = self.events.loc[self.events.day.le(20)]
        subset = self.events.loc[self.events.day.eq(21)].copy()
        poison = self.events.loc[self.events.day.eq(22)].copy()
        poison[FEATURES] = poison[FEATURES] + 10_000
        altered = pd.concat([train, poison, subset])
        altered['label'] = 1 - altered.label
        altered['scenario'] = 'ignored'
        result, _ = analyze(altered)
        columns = METHODS + [f'{method}_score' for method in METHODS]
        pd.testing.assert_frame_equal(result.loc[subset.index, columns], self.test.loc[subset.index, columns])

    def test_new_device_changes_only_an_unset_flag(self):
        for seed in range(42, 62):
            with self.subTest(seed=seed):
                original = _normal_events(np.random.default_rng(seed))
                events = generate(seed)
                device_rows = events.index[events.scenario.eq('new_device')]
                self.assertEqual(len(device_rows), 17)
                self.assertTrue(events.loc[device_rows, 'new_device'].eq(1).all())
                self.assertTrue(original.loc[device_rows, 'new_device'].eq(0).all())
                others = [feature for feature in FEATURES if feature != 'new_device']
                pd.testing.assert_frame_equal(events.loc[device_rows, others], original.loc[device_rows, others])
                pd.testing.assert_frame_equal(events.loc[events.day.le(20), FEATURES],
                                              original.loc[original.day.le(20), FEATURES])

    def test_metrics_against_label_counts(self):
        for method, row in self.metrics.set_index('method').iterrows():
            truth = self.test.label.eq(1)
            alert = self.test[method].eq(1)
            tp, fp, fn, tn = (truth & alert).sum(), (~truth & alert).sum(), (truth & ~alert).sum(), (~truth & ~alert).sum()
            self.assertEqual((row.TP, row.FP, row.FN, row.TN), (tp, fp, fn, tn))
            self.assertAlmostEqual(row.precision, tp / (tp + fp))
            self.assertAlmostEqual(row.recall, tp / (tp + fn))
            self.assertAlmostEqual(row.f1, 2 * tp / (2 * tp + fp + fn))


if __name__ == '__main__':
    unittest.main()
