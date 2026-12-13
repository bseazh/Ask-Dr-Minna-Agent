"""Domain: parent data requests (WP6.1, P4/G-13 — Spec REQ-1).

Parents submit ``delete`` / ``export`` requests; NOTHING happens until an ops
accepts. The purge worker only consumes ``accepted`` delete requests — a fresh
submission sits at ``submitted`` (已提交、待受理) and cannot be swept by the
30-second worker tick (that was the G-13 trap: reusing the legacy ``pending``
status would have purged the parent's data half a minute after they tapped
"request deletion").
"""
