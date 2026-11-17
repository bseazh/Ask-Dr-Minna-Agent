"""Issue #1: deterministic send-cost, stall and cancellation regression checks."""
import asyncio
import pytest
from minna_pacing import AudioPacer

@pytest.mark.asyncio
async def test_send_cost_does_not_accumulate_and_stalls_do_not_burst():
    now=[0.0];sent=[]
    async def sleep(delay):now[0]+=delay
    pacer=AudioPacer(clock=lambda:now[0],sleep=sleep)
    for _ in range(100):
        await pacer.wait();sent.append(now[0]);now[0]+=.008
    assert sent[-1]==pytest.approx(3.96)
    assert all(b-a >= .039999 for a,b in zip(sent,sent[1:]))
    now[0]+=2
    await pacer.wait();first=now[0]
    await pacer.wait()
    assert now[0]-first==pytest.approx(.04)

@pytest.mark.asyncio
async def test_cancel_during_wait_does_not_complete_send_slot():
    async def sleep(delay):raise asyncio.CancelledError
    pacer=AudioPacer(clock=lambda:0,sleep=sleep)
    await pacer.wait()
    with pytest.raises(asyncio.CancelledError):await pacer.wait()
