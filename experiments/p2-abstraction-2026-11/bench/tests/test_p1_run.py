import importlib.util
import threading
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / 'aws' / 'p1_run.py'
spec = importlib.util.spec_from_file_location('p1_run', PATH)
p1 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p1)


def test_memory_budget_waits_for_room_and_runs_oversized_alone():
    # K4/K2 truth jobs were OOM-killed when eight 9-15 GB solves started together on 64 GiB.
    budget = p1.MemoryBudget(10)
    assert budget.acquire(6) == 6
    admitted = threading.Event()

    def second():
        budget.acquire(6)
        admitted.set()

    thread = threading.Thread(target=second)
    thread.start()
    assert not admitted.wait(0.2)
    budget.release(6)
    assert admitted.wait(5)
    thread.join()
    budget.release(6)
    assert budget.acquire(50) == 10
