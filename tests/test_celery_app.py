import threading

from distributary.worker.app import app
from distributary.worker.tasks import check_build


def test_app_is_current_in_other_threads() -> None:
    """FastAPI 的同步端点跑在线程池里，shared_task 代理按线程解析 current_app。"""
    seen: list[object] = []

    def probe() -> None:
        seen.append(check_build.app)

    thread = threading.Thread(target=probe)
    thread.start()
    thread.join()
    assert len(seen) == 1
    assert seen[0] is app
