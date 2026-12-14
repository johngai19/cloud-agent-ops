"""成本护栏测试：单任务预算与支出速率熔断器的状态转换。"""

import pytest

from agent.cost_guard import BreakerOpen, SpendRateBreaker, TaskBudget


class FakeClock:
    def __init__(self, start=1000.0):
        self.now = start

    def __call__(self):
        return self.now


def test_task_budget_reports_exceeded_only_after_limit():
    budget = TaskBudget(max_cost=0.05)
    assert not budget.exceeded(0.049)
    assert budget.exceeded(0.05)


def test_task_budget_rejects_non_positive_limit():
    with pytest.raises(ValueError):
        TaskBudget(max_cost=0)


def test_breaker_opens_when_window_spend_reaches_limit():
    clock = FakeClock()
    breaker = SpendRateBreaker(window_seconds=600, max_spend=1.0, cooldown_seconds=300, clock=clock)
    breaker.record("tenant-a", 0.6)
    breaker.check("tenant-a")
    breaker.record("tenant-a", 0.4)
    with pytest.raises(BreakerOpen) as info:
        breaker.check("tenant-a")
    assert info.value.tenant == "tenant-a"
    assert breaker.state("tenant-a") == "open"


def test_breaker_is_per_tenant():
    clock = FakeClock()
    breaker = SpendRateBreaker(window_seconds=600, max_spend=1.0, cooldown_seconds=300, clock=clock)
    breaker.record("tenant-a", 1.5)
    breaker.check("tenant-b")
    assert breaker.state("tenant-b") == "closed"


def test_spend_outside_window_does_not_count():
    clock = FakeClock()
    breaker = SpendRateBreaker(window_seconds=600, max_spend=1.0, cooldown_seconds=300, clock=clock)
    breaker.record("t", 0.9)
    clock.now += 601
    breaker.record("t", 0.2)
    breaker.check("t")
    assert breaker.window_spend("t") == pytest.approx(0.2)


def test_half_open_allows_one_probe_then_closes_or_reopens():
    clock = FakeClock()
    breaker = SpendRateBreaker(window_seconds=600, max_spend=1.0, cooldown_seconds=300, clock=clock)
    breaker.record("t", 1.2)
    with pytest.raises(BreakerOpen):
        breaker.check("t")
    clock.now += 299
    with pytest.raises(BreakerOpen):
        breaker.check("t")
    clock.now += 2
    breaker.check("t")  # 冷却期满，放行一个探测任务
    assert breaker.state("t") == "half_open"
    with pytest.raises(BreakerOpen):
        breaker.check("t")  # 探测未结束前不放行第二个
    breaker.record("t", 0.01)
    breaker.probe_finished("t")
    assert breaker.state("t") == "closed"
    assert breaker.window_spend("t") == 0.0


def test_half_open_reopens_when_spend_continues_while_open():
    clock = FakeClock()
    breaker = SpendRateBreaker(window_seconds=3600, max_spend=1.0, cooldown_seconds=60, clock=clock)
    breaker.record("t", 1.2)
    with pytest.raises(BreakerOpen):
        breaker.check("t")
    clock.now += 30
    breaker.record("t", 0.95)  # 打开期间仍在运行的存量任务结束，支出继续记入
    clock.now += 31
    breaker.check("t")
    breaker.record("t", 0.1)
    breaker.probe_finished("t")
    assert breaker.state("t") == "open"


def test_manual_reset_closes_breaker_and_clears_window():
    clock = FakeClock()
    breaker = SpendRateBreaker(window_seconds=600, max_spend=1.0, cooldown_seconds=300, clock=clock)
    breaker.record("t", 2.0)
    with pytest.raises(BreakerOpen):
        breaker.check("t")
    breaker.reset("t")
    breaker.check("t")
    assert breaker.window_spend("t") == 0.0


def test_check_reports_probe_admission():
    clock = FakeClock()
    breaker = SpendRateBreaker(window_seconds=600, max_spend=1.0, cooldown_seconds=60, clock=clock)
    assert breaker.check("t") is False
    breaker.record("t", 1.0)
    with pytest.raises(BreakerOpen):
        breaker.check("t")
    clock.now += 61
    assert breaker.check("t") is True
