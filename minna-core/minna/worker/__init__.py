"""Async background workers (Spec 03 Step 3).

``queue.py`` replaces Redis with the ``job_queue`` table (PG) or a store-backed
list (memory). ``transcribe.py`` and ``ov_ingest.py`` implement the media and
knowledge-base legs of the ingest pipeline.
"""
