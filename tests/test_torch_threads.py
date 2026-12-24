"""PyTorch's thread count follows the container's CPU limit, not the machine's cores."""

import pytest
import torch

from stepwise.ml import registry


@pytest.mark.parametrize("cpu_max, visible, expected", [
    ("100000 100000\n", 6, 1),    # --cpus=1 on a 6-core machine
    ("150000 100000\n", 6, 2),    # 1.5 CPUs rounds up
    ("200000 100000\n", 6, 2),
    ("max 100000\n", 6, 6),       # no quota
    ("800000 100000\n", 4, 4),    # a quota over the visible CPUs doesn't add any
    (None, 4, 4),                 # no cgroup file (e.g. macOS)
    ("50000 100000\n", 6, 1),     # half a CPU still gets one thread
])
def test_cpu_threads(cpu_max, visible, expected):
    assert registry.cpu_threads(cpu_max, visible) == expected


@pytest.fixture
def fresh(monkeypatch, tmp_path):
    """A 1-CPU quota, no thread override, and torch's thread count restored after."""
    before = torch.get_num_threads()
    cpu_max = tmp_path / "cpu.max"
    cpu_max.write_text("100000 100000\n")
    monkeypatch.setattr(registry, "CPU_MAX", cpu_max)
    monkeypatch.setattr(registry, "_threads_set", False)
    monkeypatch.delenv("OMP_NUM_THREADS", raising=False)
    torch.set_num_threads(3)
    yield
    torch.set_num_threads(before)


def test_sets_torch_threads_from_the_quota(fresh):
    registry._set_torch_threads()
    assert torch.get_num_threads() == 1


def test_an_explicit_omp_num_threads_wins(fresh, monkeypatch):
    monkeypatch.setenv("OMP_NUM_THREADS", "3")
    registry._set_torch_threads()
    assert torch.get_num_threads() == 3


def test_runs_once(fresh):
    registry._set_torch_threads()
    torch.set_num_threads(3)  # e.g. changed on purpose later
    registry._set_torch_threads()
    assert torch.get_num_threads() == 3
