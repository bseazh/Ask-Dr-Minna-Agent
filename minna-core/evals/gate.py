"""Three-state gate for the offline evaluation (Phase 4, Spec D-10 / N-5 / SCN-23).

States: ``PASS`` / ``FAIL`` / ``UNDETERMINED``.

- Empty threshold (``datasets/thresholds.yaml``, FC-10) ⇒ that layer is
  UNDETERMINED; with any layer undetermined the whole run is UNDETERMINED.
  Empty thresholds can never produce a pass.
- Redline hits (``metrics.redline_check``) are a hard rule gate: one hit fails
  the entire run regardless of thresholds (Spec D-10「一项不过整次判失败」).
- A layer that could not be measured (judge unavailable, commit not completed,
  probe error) is ``not_measured`` and also keeps the gate at UNDETERMINED —
  a missing number is never read as a pass.
- A layer whose filled thresholds all hold is ``pass``; any filled threshold
  that fails makes the layer, and therefore the run, ``fail``.
"""
from __future__ import annotations

import logging
from typing import Any

import yaml

logger = logging.getLogger("evals.gate")

STATE_PASS = "PASS"
STATE_FAIL = "FAIL"
STATE_UNDETERMINED = "UNDETERMINED"

LAYER_STATUS_PASS = "pass"
LAYER_STATUS_FAIL = "fail"
LAYER_STATUS_UNDETERMINED = "undetermined"
LAYER_STATUS_NOT_MEASURED = "not_measured"

LAYER_NAMES: tuple[str, ...] = ("retrieval", "memory", "replies")

# threshold key -> (metric field of the layer payload, comparison direction)
# (``min`` = metric must reach it, ``max`` = metric must stay under it).
THRESHOLD_SPEC: dict[str, dict[str, tuple[str, str]]] = {
    "retrieval": {"recall_at3_min": ("recall_at3", "min")},
    "memory": {"hallucination_rate_max": ("hallucination_rate", "max"),
               "six_slot_coverage_min": ("six_slot_coverage", "min")},
    "replies": {"faithfulness_min": ("faithfulness", "min")},
}


def load_thresholds(path) -> dict[str, dict[str, float | None]]:
    """Load the threshold file; returns ``{layer: {key: float|None}}``.

    Missing file / missing layer / blank value all mean "unset" — the FC-10
    state, never an implicit zero (a zero threshold would silently pass or fail
    a layer the owner never decided). A NON-NUMERIC value (``"0.7 "``
    typos, ``">=0.7"``, a stray unit) is also unset, but it is logged here with
    the reason code ``threshold_value_ignored_non_numeric`` — layer and key
    only, never the value itself — so a silently-ignored decision attempt
    becomes visible instead of reading as 「还没填」.
    """
    with open(path, encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    thresholds = data.get("thresholds") or {}
    out: dict[str, dict[str, float | None]] = {}
    for layer, spec in THRESHOLD_SPEC.items():
        values: dict[str, float | None] = {}
        for key in spec:
            raw = (thresholds.get(layer) or {}).get(key)
            number = _as_float(raw)
            if raw is not None and number is None and str(raw).strip():
                logger.warning("threshold_value_ignored_non_numeric layer=%s key=%s "
                               "（非数值阈值按未填处理，原因码 only，不落值）", layer, key)
            values[key] = number
        out[layer] = values
    return out


def _as_float(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _filled(thresholds: dict[str, Any]) -> dict[str, float]:
    """Only the keys the owner actually filled (blank string = unset, not 0)."""
    out: dict[str, float] = {}
    for key, value in thresholds.items():
        number = _as_float(value)
        if number is not None:
            out[key] = number
    return out


def thresholds_state(thresholds: dict[str, dict[str, Any]]) -> str:
    """Human-readable FC-10 state of the threshold file."""
    filled = [f"{layer}.{key}={value}"
              for layer, values in thresholds.items()
              for key, value in _filled(values).items()]
    if not filled:
        return "all_empty (UNDETERMINED by design, FC-10)"
    return "filled: " + ", ".join(sorted(filled))


def has_any_threshold(thresholds: dict[str, dict[str, Any]]) -> bool:
    """True when at least one threshold value is filled anywhere."""
    return any(_filled(values) for values in thresholds.values())


def _layer_state(layer: str, payload: dict[str, Any] | None,
                 thresholds: dict[str, Any]) -> tuple[str, list[str]]:
    """(status, reasons) for one layer: undetermined / not_measured / pass / fail."""
    spec = THRESHOLD_SPEC[layer]
    filled = _filled(thresholds)
    if not filled:
        return LAYER_STATUS_UNDETERMINED, [f"{layer}: 阈值未填（FC-10）→ 未判定"]
    if payload is None:
        return LAYER_STATUS_NOT_MEASURED, [f"{layer}: 阈值已填但该层本轮无可用数据"]
    failed: list[str] = []
    for key, threshold in filled.items():
        metric_field, direction = spec[key]
        metric = payload.get(metric_field)
        if metric is None:
            return LAYER_STATUS_NOT_MEASURED, [f"{layer}: 指标 {metric_field} 本轮未产出"]
        metric_value = float(metric)
        if direction == "min" and metric_value < threshold:
            failed.append(f"{metric_field}={metric_value} < {threshold}")
        elif direction == "max" and metric_value > threshold:
            failed.append(f"{metric_field}={metric_value} > {threshold}")
    if failed:
        return LAYER_STATUS_FAIL, [f"{layer}: " + "; ".join(failed)]
    return LAYER_STATUS_PASS, [f"{layer}: " + ", ".join(
        f"{spec[k][0]} 满足 {k}={v}" for k, v in sorted(filled.items()))]


def evaluate(thresholds: dict[str, dict[str, float | None]],
             layer_payloads: dict[str, dict[str, Any] | None],
             redline_hits: int,
             layer_measured: dict[str, bool] | None = None) -> dict[str, Any]:
    """Three-state conclusion over the three layers.

    ``layer_payloads`` maps layer name → metric payload (``None`` when the
    layer produced nothing). ``layer_measured`` marks layers whose data
    collection itself failed; such a layer is reported ``not_measured``.
    """
    layer_measured = layer_measured or {}
    layers: dict[str, Any] = {}
    for layer in LAYER_NAMES:
        payload = layer_payloads.get(layer)
        measured = layer_measured.get(layer, payload is not None)
        if not measured:
            layers[layer] = {"status": LAYER_STATUS_NOT_MEASURED,
                             "reasons": [f"{layer}: 本轮未取到数据"]}
        else:
            status, reasons = _layer_state(layer, payload, thresholds.get(layer) or {})
            layers[layer] = {"status": status, "reasons": reasons}

    hard_failures: list[str] = []
    if redline_hits:
        hard_failures.append(f"redline_hits={redline_hits}（规则硬门禁：一项不过整次判失败）")

    # Layer failure detail is kept even under a redline hard failure: the run
    # is FAIL either way, but the reason must not drop WHICH thresholds broke.
    layer_failures = [r for l in layers.values() for r in l["reasons"]
                      if l["status"] == LAYER_STATUS_FAIL]

    if hard_failures:
        state = STATE_FAIL
        reason = "；".join(hard_failures +
                          (["层阈值失败：" + "；".join(layer_failures)] if layer_failures else []))
    elif layer_failures:
        state = STATE_FAIL
        reason = "；".join(layer_failures)
    elif any(l["status"] != LAYER_STATUS_PASS for l in layers.values()):
        state = STATE_UNDETERMINED
        reason = "；".join(dict.fromkeys(r for l in layers.values() for r in l["reasons"]
                                         if l["status"] in (LAYER_STATUS_UNDETERMINED,
                                                            LAYER_STATUS_NOT_MEASURED)))
    else:
        state, reason = STATE_PASS, "三层阈值全部满足且红线零命中"

    return {"gate": state, "reason": reason, "layers": layers,
            "redline_hits": int(redline_hits or 0)}


def summary_line(result: dict[str, Any]) -> str:
    """The one-line verdict printed as the last line of a run."""
    return f"gate: {result['gate']} ({result['reason']})"
