import pytest

from core.data_loader import OperationRules


@pytest.fixture
def make_rules():
    """손계산 예제용 규칙. FC (0,0), 마감·운행 상한 100, 나머지는 운영 규칙 값."""
    def _make(**overrides) -> OperationRules:
        values = dict(
            fc_x=0, fc_y=0, departure_time=0, fc_deadline=100, max_duration=100,
            distance_time_rule="travel_time = euclidean_distance",
            max_active_routes=6, min_suppliers_per_route=3,
            fixed_cost=100, cost_per_distance=1,
            underload_below_pct=50, capacity_risk_from_pct=90, deadline_slack_alert=15,
            capacity_candidates=(110, 120, 130, 140, 150), preferred_capacity=120,
            baseline_version="baseline-v1", constraints_version="demo-v1", cost_model_version="cost-v1",
        )
        values.update(overrides)
        return OperationRules(**values)
    return _make
