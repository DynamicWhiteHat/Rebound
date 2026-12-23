import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import LeaveOneGroupOut
from collections import Counter


SWALLOW = 2
STEP_S = 0.1                      # 200 ms window, 50% overlap
TOL = 5                           # windows of slack when matching events (0.5 s)
THRESHOLDS = [0.3, 0.4, 0.5, 0.6]
SMOOTH = [1, 5, 9]                # windows averaged (past only, so it runs live)


def runs(mask):
    """(start, end) pairs, end exclusive, for each run of True."""
    d = np.diff(np.concatenate(([0], mask.astype(int), [0])))
    return list(zip(np.where(d == 1)[0], np.where(d == -1)[0]))


def overlaps(a, b):
    return a[0] < b[1] + TOL and b[0] < a[1] + TOL


data = pd.read_csv("final_master.csv")
data = data[~data["id"].isin(["P9", "P10", "P11"])].reset_index(drop=True)
X = data.drop(columns=["id", "label", "trial_type", "file"], errors="ignore")
past = [X.groupby(data["file"]).shift(k).add_suffix(f"_lag{k}") for k in (1, 2, 3, 5, 10)]
X = pd.concat([X] + past, axis=1).fillna(0)
y, groups = data["label"].to_numpy(), data["id"].to_numpy()

proba = np.zeros(len(data))
nodes = []
for train, test in LeaveOneGroupOut().split(X, y, groups):
    rf = RandomForestClassifier(n_estimators=60, max_depth=12, min_samples_leaf=20,
                                max_features="sqrt", class_weight="balanced",
                                n_jobs=-1, random_state=42)
    rf.fit(X.iloc[train], y[train])
    proba[test] = rf.predict_proba(X.iloc[test])[:, list(rf.classes_).index(SWALLOW)]
    nodes.append(sum(t.tree_.node_count for t in rf.estimators_))
    print(f"done: {groups[test][0]}")

print(f"\nAverage total tree nodes: {np.mean(nodes):,.0f}")
print("smooth thresh | events caught | alarms correct | false alarms/min | worst subject caught")

files = list(data.groupby("file", sort=False).indices.values())
for k in SMOOTH:
    smoothed = [pd.Series(proba[i]).rolling(k, min_periods=1).mean().to_numpy() for i in files]
    for th in THRESHOLDS:
        hit, total = {}, {}
        good = alarms = 0
        for idx, p in zip(files, smoothed):
            subject = groups[idx[0]]
            true, pred = runs(y[idx] == SWALLOW), runs(p >= th)
            total[subject] = total.get(subject, 0) + len(true)
            hit[subject] = hit.get(subject, 0) + sum(any(overlaps(t, q) for q in pred) for t in true)
            alarms += len(pred)
            good += sum(any(overlaps(q, t) for t in true) for q in pred)
        recall = sum(hit.values()) / max(sum(total.values()), 1)
        precision = good / max(alarms, 1)
        fa_min = (alarms - good) / (len(data) * STEP_S / 60)
        worst = min(hit[s] / total[s] for s in total if total[s])
        print(f"{k:6d} {th:6.1f} | {recall:13.1%} | {precision:14.1%} | {fa_min:16.2f} | {worst:.1%}")

kind, caught = Counter(), {}
for idx in files:
    p = pd.Series(proba[idx]).rolling(5, min_periods=1).mean().to_numpy()
    true, pred = runs(y[idx] == SWALLOW), runs(p >= 0.3)
    for q in pred:
        if not any(overlaps(q, t) for t in true):
            label = int(np.bincount(y[idx][q[0]:q[1]]).argmax())
            kind[(data["trial_type"].iloc[idx[0]], label)] += 1
    c = caught.setdefault(groups[idx[0]], [0, 0])
    c[0] += sum(any(overlaps(t, q) for q in pred) for t in true)
    c[1] += len(true)
print("false alarms (trial type, true class):", kind.most_common())
print({s: f"{a / b:.0%}" for s, (a, b) in caught.items() if b})

# Model 2: Double-checker
K, TH = 9, 0.3        
base_cols = [c for c in X.columns if "_lag" not in c]
subjects = np.unique(groups)


def first_model(excluded):
    keep = ~np.isin(groups, excluded)
    m = RandomForestClassifier(n_estimators=60, max_depth=12, min_samples_leaf=20,
                               max_features="sqrt", class_weight="balanced",
                               n_jobs=-1, random_state=42)
    return m.fit(X[keep], y[keep])


def events(idx, prob):
    p = pd.Series(prob).rolling(K, min_periods=1).mean().to_numpy()
    true = runs(y[idx] == SWALLOW)
    out = []
    for a, b in runs(p >= TH):
        part = X[base_cols].iloc[idx[a:b]]
        desc = np.concatenate(([b - a, p[a:b].max(), p[a:b].mean(), np.argmax(p[a:b]) / (b - a)],
                               part.mean().to_numpy(), part.max().to_numpy()))
        out.append(((a, b), desc, any(overlaps((a, b), t) for t in true)))
    return out


cache = {}             
second_scores = []      # per recording: (subject, true events, detected events, scores)
for test_s in subjects:
    train_x, train_y = [], []
    # Training events come from first models that never saw test_s OR that recording's subject
    for s in subjects[subjects != test_s]:
        pair = tuple(sorted((test_s, s)))
        if pair not in cache:
            cache[pair] = first_model(pair)
        m = cache[pair]
        col = list(m.classes_).index(SWALLOW)
        for idx in files:
            if groups[idx[0]] == s:
                for _, desc, real in events(idx, m.predict_proba(X.iloc[idx])[:, col]):
                    train_x.append(desc)
                    train_y.append(real)
    second = RandomForestClassifier(n_estimators=100, max_depth=8, min_samples_leaf=5,
                                    class_weight="balanced", n_jobs=-1, random_state=42)
    second.fit(np.array(train_x), np.array(train_y))
    for idx in files:
        if groups[idx[0]] == test_s:
            found = events(idx, proba[idx])
            sc = second.predict_proba(np.array([d for _, d, _ in found]))[:, 1] if found else []
            second_scores.append((test_s, runs(y[idx] == SWALLOW), found, sc))
    print(f"second model done: {test_s}")

print("\nkeep if >= | events caught | alarms correct | false alarms/min | worst subject caught")
for keep_th in [0.0, 0.2, 0.3, 0.4, 0.5, 0.6]:
    hit, total = {}, {}
    good = alarms = 0
    for s, true, found, sc in second_scores:
        kept = [e for e, v in zip(found, sc) if v >= keep_th]
        total[s] = total.get(s, 0) + len(true)
        hit[s] = hit.get(s, 0) + sum(any(overlaps(t, e[0]) for e in kept) for t in true)
        alarms += len(kept)
        good += sum(e[2] for e in kept)
    fa_min = (alarms - good) / (len(data) * STEP_S / 60)
    worst = min(hit[s] / total[s] for s in total if total[s])
    print(f"{keep_th:10.1f} | {sum(hit.values()) / sum(total.values()):13.1%} | "
          f"{good / max(alarms, 1):14.1%} | {fa_min:16.2f} | {worst:.1%}")