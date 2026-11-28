"""Minimal Gaussian-process regression (numpy/scipy only; scikit-learn is not in the pinned environment).

Kernel: s2 * exp(-0.5 * sum((x - x')^2 / l_d^2)) + noise * I (anisotropic RBF / ARD).
Hyper-parameters by maximum marginal likelihood (L-BFGS-B, several restarts) on standardised y.
Leave-one-out predictions in closed form (Rasmussen & Williams 2006, eq. 5.12).
"""

import numpy as np
from scipy.linalg import cho_factor, cho_solve
from scipy.optimize import minimize


class GP:
    def __init__(self, restarts=8, seed=0):
        self.restarts, self.seed = restarts, seed

    def _K(self, A, B, ls, s2):
        d = (A[:, None, :] - B[None, :, :]) / ls
        return s2 * np.exp(-0.5 * (d ** 2).sum(-1))

    def _nll(self, theta, X, y):
        ls, s2, nz = np.exp(theta[:-2]), np.exp(theta[-2]), np.exp(theta[-1])
        K = self._K(X, X, ls, s2) + (nz + 1e-8) * np.eye(len(X))
        try:
            c = cho_factor(K, lower=True)
        except np.linalg.LinAlgError:
            return 1e10
        a = cho_solve(c, y)
        return 0.5 * y @ a + np.log(np.diag(c[0])).sum()

    def fit(self, X, y):
        self.X = np.asarray(X, float)
        self.mu, self.sd = y.mean(), y.std()
        self.y = (np.asarray(y, float) - self.mu) / self.sd
        d = X.shape[1]
        rng = np.random.default_rng(self.seed)
        bounds = [(np.log(0.03), np.log(10))] * d + [(np.log(0.05), np.log(20)), (np.log(1e-6), np.log(1.0))]
        best = None
        for _ in range(self.restarts):
            t0 = np.r_[rng.uniform(np.log(0.1), np.log(2), d), 0.0, np.log(0.01)]
            r = minimize(self._nll, t0, args=(self.X, self.y), method="L-BFGS-B", bounds=bounds)
            if best is None or r.fun < best.fun:
                best = r
        self.theta = best.x
        self.ls, self.s2, self.noise = np.exp(best.x[:-2]), np.exp(best.x[-2]), np.exp(best.x[-1])
        K = self._K(self.X, self.X, self.ls, self.s2) + (self.noise + 1e-8) * np.eye(len(self.X))
        self.Kinv = np.linalg.inv(K)
        self.alpha = self.Kinv @ self.y
        return self

    def predict(self, Xs, chunk=4096):
        out = []
        for i in range(0, len(Xs), chunk):
            out.append(self._K(np.asarray(Xs[i:i + chunk], float), self.X, self.ls, self.s2) @ self.alpha)
        return np.concatenate(out) * self.sd + self.mu

    def loo(self):
        """Leave-one-out predictive means (original units)."""
        pred = self.y - self.alpha / np.diag(self.Kinv)
        return pred * self.sd + self.mu
