import pytest

from app.services.vehicle_finance import check_rules


@pytest.mark.parametrize(
    "scope,link",
    [
        ("aerial", {"vehicle_type": "ordinary", "nature": "其他"}),
        ("both", {"nature": "维修"}),
        ("aerial", {"vehicle_type": "aerial", "nature": "工资"}),
        ("none", {"vehicle_type": "ordinary", "nature": "维修"}),
    ],
)
def test_invalid_assignment(scope, link):
    with pytest.raises(ValueError):
        check_rules(scope, True, link, [])


def test_public_and_legacy():
    check_rules("both", True, {"pending_reason": "跨车核对"}, [])
    check_rules("both", False, None, [])
    with pytest.raises(ValueError):
        check_rules("both", True, None, [])
