"""Custom scikit-learn-compatible monotonic estimators for explainable LoL win prediction."""

from __future__ import annotations

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit
from sklearn.base import BaseEstimator, ClassifierMixin


class MonotonicLogisticClassifier(BaseEstimator, ClassifierMixin):
    """L2-regularized Logistic Regression with box bounds enforcing domain monotonicity."""

    def __init__(
        self,
        C: float = 0.5,
        direction_signs: tuple[int, ...] = (),
        min_directional_weight: float = 0.12,
    ) -> None:
        self.C = C
        self.direction_signs = direction_signs
        self.min_directional_weight = min_directional_weight

    def fit(self, X: np.ndarray, y: np.ndarray) -> MonotonicLogisticClassifier:
        """Fit binary logistic coefficients subject to sign bounds per transformed column."""
        x_arr = np.asarray(X, dtype=np.float64)
        y_arr = np.asarray(y, dtype=np.float64).ravel()
        n_samples, n_features = x_arr.shape

        bounds: list[tuple[float | None, float | None]] = [(None, None)]
        for col_idx in range(n_features):
            sign = self.direction_signs[col_idx] if col_idx < len(self.direction_signs) else 0
            if sign > 0:
                bounds.append((float(self.min_directional_weight), None))
            elif sign < 0:
                bounds.append((None, -float(self.min_directional_weight)))
            else:
                bounds.append((None, None))

        lam = 1.0 / max(float(self.C) * max(n_samples, 1), 1e-8)
        eps = 1e-12

        def _objective(params: np.ndarray) -> tuple[float, np.ndarray]:
            intercept = params[0]
            weights = params[1:]
            logits = intercept + x_arr @ weights
            probs = expit(logits)
            nll = -np.mean(y_arr * np.log(probs + eps) + (1.0 - y_arr) * np.log(1.0 - probs + eps))
            reg = 0.5 * lam * float(np.sum(weights**2))
            diff = (probs - y_arr) / max(n_samples, 1)
            grad_b = float(np.sum(diff))
            grad_w = x_arr.T @ diff + lam * weights
            return float(nll + reg), np.concatenate([[grad_b], grad_w])

        init_params = np.zeros(1 + n_features, dtype=np.float64)
        result = minimize(_objective, init_params, jac=True, method="L-BFGS-B", bounds=bounds)

        self.classes_ = np.array([0, 1], dtype=np.int32)
        self.intercept_ = np.array([float(result.x[0])], dtype=np.float64)
        self.coef_ = np.array([result.x[1:]], dtype=np.float64)
        return self

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        """Predict [P(loss), P(win)] probabilities."""
        x_arr = np.asarray(X, dtype=np.float64)
        logits = self.intercept_[0] + x_arr @ self.coef_[0]
        probs = expit(logits)
        return np.column_stack([1.0 - probs, probs])

    def predict(self, X: np.ndarray) -> np.ndarray:
        """Predict binary class labels (0/1)."""
        return (self.predict_proba(X)[:, 1] >= 0.5).astype(np.int32)
