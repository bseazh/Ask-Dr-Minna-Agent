"""Bounded per-turn timing; only identifiers and numeric durations are emitted."""
import time

STAGES = {'asr_final', 'brain_first', 'tts_first', 'avatar_first_sent', 'avatar_turn_sent'}

class TurnTiming:
    def __init__(self, session_id, clock=time.monotonic, emit=print):
        self.session_id = session_id
        self.clock = clock
        self.emit = emit
        self.started = clock()
        self.turns = {}

    def mark(self, stage, turn):
        if stage not in STAGES or type(turn) is not int or turn < 0:
            return
        if turn not in self.turns:
            if len(self.turns) >= 32:
                del self.turns[next(iter(self.turns))]
            self.turns[turn] = {}
        marks = self.turns[turn]
        if stage in marks:
            return
        now = self.clock()
        marks[stage] = now
        line = f'voice_timing session={self.session_id} stage={stage} turn_seq={turn} elapsed_ms={int((now-self.started)*1000)}'
        if 'asr_final' in marks:
            line += f' after_asr_ms={int((now-marks["asr_final"])*1000)}'
        self.emit(line, flush=True)
