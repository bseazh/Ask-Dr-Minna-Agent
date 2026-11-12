"""Pace PCM using monotonic deadlines without catch-up bursts after stalls."""
import asyncio
import time

class AudioPacer:
    def __init__(self, interval=.04, clock=time.monotonic, sleep=asyncio.sleep):
        self.interval = interval
        self.clock = clock
        self.sleep = sleep
        self.deadline = None

    async def wait(self):
        now = self.clock()
        if self.deadline is None or now - self.deadline > self.interval:
            self.deadline = now
        delay = self.deadline - now
        if delay > 0:
            await self.sleep(delay)
        # Anchor each slot to actual wake time, avoiding catch-up packet bursts.
        self.deadline = max(self.deadline, self.clock()) + self.interval
