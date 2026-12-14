"""成本护栏：单任务预算与按租户的支出速率熔断。

两道护栏的作用面不同。单任务预算在回合循环内部起作用，一个任务的累计
估算费用到达上限即停止，防止单个失控任务烧掉预算。支出速率熔断在任务
入口起作用，统计每个租户在滑动窗口内的支出，超限后拒绝该租户的新任务，
防止大量正常大小的任务叠加成成本突增。

熔断器三种状态：closed 正常放行；open 拒绝新任务，冷却期满后转
half_open；half_open 只放行一个探测任务。探测结束时统计熔断打开以来记入的支出
（打开前的突增已被处置，不再计入；打开期间仍在运行的存量任务结束时
记入的支出计入），低于上限则 closed 并清空窗口，否则重新 open。人工
复核后可用 reset 直接闭合。

状态保存在进程内存中，单副本部署直接可用；多副本部署时窗口支出须放
到共享存储（第 15 章给出按网关用量数据汇总的做法），本类的接口不变。
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field


class BreakerOpen(RuntimeError):
    """租户的支出熔断处于打开状态，新任务被拒绝。"""

    def __init__(self, tenant: str, window_spend: float, retry_after: float) -> None:
        super().__init__(
            f"spend breaker open for tenant {tenant}: window spend {window_spend:.4f}, "
            f"retry after {retry_after:.0f}s"
        )
        self.tenant = tenant
        self.window_spend = window_spend
        self.retry_after = retry_after


@dataclass(frozen=True)
class TaskBudget:
    """单任务的费用上限，币种与价目表一致。"""

    max_cost: float

    def __post_init__(self) -> None:
        if self.max_cost <= 0:
            raise ValueError("max_cost must be positive")

    def exceeded(self, spent: float) -> bool:
        return spent >= self.max_cost


@dataclass
class _TenantState:
    events: deque[tuple[float, float]] = field(default_factory=deque)
    state: str = "closed"
    opened_at: float = 0.0
    probe_in_flight: bool = False


class SpendRateBreaker:
    """按租户统计滑动窗口支出的熔断器。"""

    def __init__(
        self,
        window_seconds: float,
        max_spend: float,
        cooldown_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if window_seconds <= 0 or max_spend <= 0 or cooldown_seconds <= 0:
            raise ValueError("window_seconds, max_spend and cooldown_seconds must be positive")
        self._window = window_seconds
        self._max = max_spend
        self._cooldown = cooldown_seconds
        self._clock = clock
        self._tenants: dict[str, _TenantState] = {}

    def _get(self, tenant: str) -> _TenantState:
        return self._tenants.setdefault(tenant, _TenantState())

    def _prune(self, st: _TenantState, now: float) -> None:
        while st.events and st.events[0][0] <= now - self._window:
            st.events.popleft()

    def window_spend(self, tenant: str) -> float:
        st = self._get(tenant)
        self._prune(st, self._clock())
        return sum(amount for _, amount in st.events)

    def state(self, tenant: str) -> str:
        return self._get(tenant).state

    def record(self, tenant: str, amount: float) -> None:
        """记入一笔已发生的支出（任务结束时调用）。"""
        if amount <= 0:
            return
        st = self._get(tenant)
        st.events.append((self._clock(), amount))

    def check(self, tenant: str) -> bool:
        """任务入口调用：拒绝则抛 BreakerOpen；放行时返回该任务是否为探测任务。

        调用方只对探测任务调用 probe_finished，熔断打开前已在运行的存量任务
        结束时不改变熔断状态。
        """
        st = self._get(tenant)
        now = self._clock()
        self._prune(st, now)
        spend = sum(amount for _, amount in st.events)
        if st.state == "closed":
            if spend >= self._max:
                st.state = "open"
                st.opened_at = now
                raise BreakerOpen(tenant, spend, self._cooldown)
            return False
        if st.state == "open":
            remaining = st.opened_at + self._cooldown - now
            if remaining > 0:
                raise BreakerOpen(tenant, spend, remaining)
            st.state = "half_open"
            st.probe_in_flight = True
            return True
        # half_open：探测任务未结束前不放行第二个
        if st.probe_in_flight:
            raise BreakerOpen(tenant, spend, self._cooldown)
        st.probe_in_flight = True
        return True

    def probe_finished(self, tenant: str) -> None:
        """探测任务结束时调用；只在 half_open 状态下改变状态。"""
        st = self._get(tenant)
        if st.state != "half_open":
            return
        st.probe_in_flight = False
        now = self._clock()
        since_open = sum(amount for ts, amount in st.events if ts > st.opened_at)
        if since_open >= self._max:
            st.state = "open"
            st.opened_at = now
        else:
            st.state = "closed"
            st.events.clear()

    def reset(self, tenant: str) -> None:
        """人工复核后闭合熔断并清空窗口。"""
        self._tenants[tenant] = _TenantState()
