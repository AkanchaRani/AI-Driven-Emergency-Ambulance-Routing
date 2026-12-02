"""Reproducible synthetic training and held-out evaluation."""
from random import Random

import pandas as pd
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.metrics import accuracy_score, mean_absolute_error
from sklearn.model_selection import train_test_split

SEVERITY_FIELDS = ["alert", "breathing_issue", "bleeding", "mobility"]
ETA_FIELDS = ["km", "base_minutes", "congestion"]


def train():
    rng = Random(42)
    observations = []
    for _ in range(1400):
        alert, breathing, bleeding, mobility = [rng.randrange(2) for _ in range(4)]
        severity = ("Critical" if not alert or breathing
                    else "High" if bleeding else "Moderate" if not mobility else "Low")
        km = rng.uniform(0.05, 40)
        base = km * rng.uniform(1.2, 3)
        traffic = rng.uniform(1, 2.5)
        observations.append([alert, breathing, bleeding, mobility, severity,
                             km, base, traffic, max(0, base * traffic + rng.gauss(0, 0.4))])

    data = pd.DataFrame(observations, columns=[
        *SEVERITY_FIELDS, "severity", *ETA_FIELDS, "minutes"
    ])
    train_rows, test_rows = train_test_split(data, test_size=0.2, random_state=42)
    severity_model = RandomForestClassifier(n_estimators=64, random_state=42)
    eta_model = RandomForestRegressor(n_estimators=64, min_samples_leaf=2, random_state=42)
    severity_model.fit(train_rows[SEVERITY_FIELDS], train_rows.severity)
    eta_model.fit(train_rows[ETA_FIELDS], train_rows.minutes)
    metrics = {
        "dataset": "synthetic", "training_rows": len(train_rows), "test_rows": len(test_rows),
        "severity_accuracy": round(accuracy_score(
            test_rows.severity, severity_model.predict(test_rows[SEVERITY_FIELDS])), 3),
        "eta_mae_minutes": round(mean_absolute_error(
            test_rows.minutes, eta_model.predict(test_rows[ETA_FIELDS])), 3)
    }
    return severity_model, eta_model, metrics


severity_model, eta_model, METRICS = train()


def classify(features):
    return str(severity_model.predict(pd.DataFrame([features], columns=SEVERITY_FIELDS))[0])


def predict_eta(km, base_minutes, congestion):
    if not km:
        return 0
    prediction = eta_model.predict(pd.DataFrame(
        [[km, base_minutes, congestion]], columns=ETA_FIELDS
    ))[0]
    # Use the route estimate outside the training domain or on very short legs.
    if not 0.25 <= km <= 40 or base_minutes < km * 1.2 or base_minutes > km * 3:
        prediction = base_minutes * congestion
    return round(float(prediction), 1)
