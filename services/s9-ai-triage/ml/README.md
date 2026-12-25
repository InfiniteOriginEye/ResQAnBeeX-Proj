# S9 ML Triage Artifacts (`services/s9-ai-triage/ml/`)

Offline-trained scikit-learn `GradientBoostingClassifier` serving the Phase 15 raise-only hybrid triage engine in S9.

## Files

- `training_data.csv` — Deterministic synthetic labeled dataset (seed `42`, all 20 `incident_type` keys across 4 classes: `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`).
- `model.joblib` — Serialized scikit-learn `Pipeline` (`ColumnTransformer` + `GradientBoostingClassifier(n_estimators=50, max_depth=3, random_state=42)`).
- `model_meta.json` — Training timestamp, `sklearn_version`, seed, row counts, label distribution, fixed keyword vocabulary, region buckets, and held-out test metrics (ML vs rules baseline vs hybrid accuracy, per-class P/R/F1, confusion matrix).

## Retraining & Evaluation

```powershell
cd services\s9-ai-triage
# Retrain model.joblib + model_meta.json (exits 0 iff held-out accuracy >= 0.85)
..\s1-incident-intake\.venv\Scripts\python.exe -m app.ml.training

# Re-evaluate shipped model artifact without overwriting
..\s1-incident-intake\.venv\Scripts\python.exe -m app.ml.training --evaluate-only
```

## Runtime Version Note

- Local dev venv uses Python `3.14.0` with `scikit-learn==1.10.0`, `joblib==1.6.0`, `pandas==3.1.2`, `numpy==2.5.5`.
- `Dockerfile` targets `python:3.12-slim`. Check `model_meta.json`'s `sklearn_version` if rebuilding container images with an older `scikit-learn` release; re-run `python -m app.ml.training` inside the target Python/sklearn environment if unpickling warns or fails.

## Known Limitations (Phase 15)

- Trained on synthetic data only; real-world accuracy is unverified.
- Static model (no online learning, no scheduled retrain, no drift detection).
- Single global model (no per-region or per-incident-type sub-models).
- Explainability limited to rules vs ML divergence logs/metrics (no SHAP/LIME).
