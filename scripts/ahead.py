"""서로 기대지 않는 자료원 묶음을 미리 동시에 받는다(5단계).

묶음 하나 = 스레드 하나, 묶음 안은 차례대로다(같은 호스트에 한꺼번에 몰리지 않게). 함수는 값만 돌려주고 data 는 부르는 쪽(주
스레드)이 종전 자리에서 쓴다 — 덮는 순서와 보존 규칙이 바뀌지 않는다. 마감을 넘긴 함수는 빈 값으로 넘긴다(그 자리의 「못 받음」
처리와 같다). 늦게 끝난 결과는 버린다. COLLECT_SERIAL=1 이면 종전처럼 부르는 자리에서 하나씩 받는다.
"""
import os
import threading
import time


class Ahead:
    def __init__(self, log=print):
        self.log, self.jobs, self.late = log, {}, []

    def start(self, group, fns, deadline_s):
        """fns = [함수, ...]. 이름(__name__)으로 take 에서 찾는다."""
        if os.environ.get("COLLECT_SERIAL", "").strip() == "1" or not fns:
            return
        end = time.monotonic() + deadline_s
        cells = [{"group": group, "end": end, "done": threading.Event(), "fn": f} for f in fns]
        self.jobs.update({c["fn"].__name__: c for c in cells})

        def work():
            for c in cells:
                t = time.monotonic()
                try:
                    c["value"] = c["fn"]()
                except Exception as e:                # noqa: BLE001 — take 가 주 스레드에서 그대로 다시 낸다
                    c["error"] = e
                c["took"] = round(time.monotonic() - t, 1)
                c["done"].set()
        threading.Thread(target=work, name=f"ahead-{group}", daemon=True).start()

    def take(self, fn, empty=None):
        """미리 받은 값. 시작하지 않은 함수면 지금 부른다. 마감을 넘기면 empty."""
        c = self.jobs.pop(fn.__name__, None)
        if c is None:
            return fn()
        if not c["done"].wait(max(0.0, c["end"] - time.monotonic())):
            self.late.append(fn.__name__)
            self.log(f"[동시수집] {c['group']} · {fn.__name__} 마감 초과 — 이번 런은 직전 값을 잇는다")
            return {} if empty is None else empty
        self.log(f"[동시수집] {c['group']} · {fn.__name__} {c['took']}초")
        if "error" in c:
            raise c["error"]
        return c["value"]
