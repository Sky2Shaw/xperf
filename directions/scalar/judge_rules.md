# Scalar Direction — Judge Decision Table

Inputs: EvalResult, optional ProfileSummary, PatchMeta, FamilyRegistry.

| Conditions                                                                                                              | Status                              | Recommendations                          |
|-------------------------------------------------------------------------------------------------------------------------|-------------------------------------|------------------------------------------|
| compile fail OR correctness fail                                                                                        | rejected                            | append failure mode to family            |
| compile pass + correctness pass + target_metric.static_delta_pct <= -3 + performance.delta_pct >= -1 + not profiled     | accepted_partial_static             | run_profile, keep_in_partial_pool        |
| above + profiled + profile.target_metric_diff.delta_pct <= -5 + confidence.is_statistically_significant                  | accepted_partial_profiled           | consider_for_stack                       |
| performance.delta_pct >= 5 + correctness pass                                                                            | accepted_final                      | promote                                   |
| target_metric not improved AND performance non-regressive                                                                | validated_local                     | low_priority_keep                        |

Bottleneck-shift signal:
- If profile.verdict.bottleneck_shift mentions transfer/pipeline,
  append `"diagnose_after_patch:transfer"` (or pipeline) to recommendations.

Stack composition:
- Combine only patches with non-overlapping touch_fingerprint and no entries in conflicts_with.
- Prefer mixing actions whose expected_effect targets distinct metrics.
