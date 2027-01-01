"""Generate a six-hour synthetic JSONL capture for --replay."""
from datetime import datetime, timezone
import json
import math
import random

random.seed(42)
start = 1767225600
raw = 60000
changes = []
for i in range(721):
    t = start + i * 30
    if i == 0:
        last = raw
    else:
        load = 8 + 3 * math.sin(i / 29) + random.uniform(-1.5, 1.5)
        if 60 <= i < 98 or 380 <= i < 446 or 620 <= i < 643:
            load += 10
        if 110 <= i < 146:  # 18 minutes shows both held power and confirmed zero.
            load = 0
        raw += round(load)
    stamp = datetime.fromtimestamp(t, timezone.utc).isoformat()
    if not (190 < i < 241 or 500 < i < 530):
        print(json.dumps(dict(Time=stamp, Type="SCM+", Message=dict(
            EndpointID=12345678, Consumption=raw))))
    if i and i % 10 == 0:
        changes.insert(0, raw - last)
        last = raw
        if i == 250:
            print(json.dumps(dict(Time=stamp, Type="IDM", Message=dict(
                ERTSerialNumber=12345678, ConsumptionIntervalCount=i // 10,
                LastConsumptionCount=raw, TransmitTimeOffset=0,
                DifferentialConsumptionIntervals=changes))))
