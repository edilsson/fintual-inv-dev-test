from app.optimization.base import OptimizationResult, PortfolioOptimizer
from app.optimization.cvar import CVaROptimizer
from app.optimization.mean_variance import MeanVarianceOptimizer

# Registry of available strategies. Adding a method = implement the protocol + register here.
OPTIMIZERS: dict[str, PortfolioOptimizer] = {
    MeanVarianceOptimizer.risk_measure: MeanVarianceOptimizer(),
    CVaROptimizer.risk_measure: CVaROptimizer(),
}
DEFAULT_RISK_MEASURE = MeanVarianceOptimizer.risk_measure

__all__ = ["OPTIMIZERS", "DEFAULT_RISK_MEASURE", "OptimizationResult", "PortfolioOptimizer"]
