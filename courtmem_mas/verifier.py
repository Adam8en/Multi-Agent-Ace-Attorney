"""Deterministic hard conflict, revision, and temporal-physical verifier (Python rule engine)."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from .memory import TieredProvenanceBlackboard
from .schemas import ConflictEvent, RevisableFact, TestimonyClaim


def parse_hhmm(value: Optional[str]) -> Optional[int]:
    """Convert 'HH:MM' to minutes since 00:00."""
    if not value or not isinstance(value, str):
        return None
    m = re.search(r"\b(\d{1,2}):(\d{2})\b", value.strip())
    if not m:
        return None
    hh, mm = int(m.group(1)), int(m.group(2))
    if 0 <= hh <= 23 and 0 <= mm <= 59:
        return hh * 60 + mm
    return None


def normalize_building(location: Optional[str], zone_keywords: Optional[Dict[str, List[str]]] = None) -> Optional[str]:
    if not location:
        return None
    loc = str(location)
    if zone_keywords:
        crime_kw = zone_keywords.get("crime_zone") or []
        outside_kw = zone_keywords.get("outside_zone") or []
        crime_label = str(zone_keywords.get("crime_zone_label") or (crime_kw[0] if crime_kw else "ZONE_A"))
        outside_label = str(zone_keywords.get("outside_zone_label") or (outside_kw[0] if outside_kw else "ZONE_B"))
        if any(tok in loc for tok in crime_kw):
            return crime_label
        if any(tok in loc for tok in outside_kw):
            return outside_label
    if any(tok in loc for tok in ("A栋", "302", "305", "中控室", "A楼")):
        return "A栋"
    if any(tok in loc for tok in ("B栋", "咖啡厅", "报告厅", "B楼")):
        return "B栋"
    if any(tok in loc for tok in ("东翼", "408", "409", "地下安保室")):
        return "东翼"
    if any(tok in loc for tok in ("西翼", "主展厅", "咖啡吧", "贵宾室")):
        return "西翼"
    if "前台" in loc:
        return "西翼" if "展厅" in loc else "B栋"
    return loc.strip()


def intervals_overlap(s1: int, e1: int, s2: int, e2: int) -> bool:
    return max(s1, s2) <= min(e1, e2)


def interval_gap_minutes(s1: int, e1: int, s2: int, e2: int) -> int:
    if intervals_overlap(s1, e1, s2, e2):
        return 0
    if e1 < s2:
        return s2 - e1
    return s1 - e2


NON_PERSON_FACT_KEY_PREFIXES = (
    "crime_window",
    "vault_open_mode",
    "external_access",
    "weapon_",
    "autopsy_",
    "victim_",
    "scene_",
)


def _is_non_person_fact(fact_key: Optional[str]) -> bool:
    """Global crime/scene/hardware facts (e.g., crime_window) must never be treated as a suspect's personal whereabouts."""
    key = str(fact_key or "").strip().lower()
    if not key:
        return False
    return any(key == p or key.startswith(p) for p in NON_PERSON_FACT_KEY_PREFIXES)


class DeterministicVerifier:
    """Runs purely rule-based checks on proposed memory updates and current blackboard state."""

    def __init__(self) -> None:
        self._conflict_seq = 0

    def _next_cid(self) -> str:
        self._conflict_seq += 1
        return f"C{self._conflict_seq:03d}"

    def check_t1_revisions(
        self,
        bb: TieredProvenanceBlackboard,
        proposed_t1: List[Dict[str, Any]],
        step: int,
        doc_id: str,
        doc_text: str,
    ) -> Tuple[List[Dict[str, Any]], List[ConflictEvent]]:
        """Separate clean new T1 facts from T1 revision/override conflicts requiring arbitration."""
        clean_new: List[Dict[str, Any]] = []
        revision_conflicts: List[ConflictEvent] = []

        for item in proposed_t1:
            fkey = str(item.get("fact_key", "")).strip()
            if not fkey:
                continue
            # Guard: global non-person facts like crime_window must not carry a suspect entity ID
            if _is_non_person_fact(fkey) and item.get("entity") in bb.suspects:
                item["entity"] = None

            # Accept revises_existing whether placed at top-level or nested inside structured_value
            sv = item.get("structured_value") if isinstance(item.get("structured_value"), dict) else {}
            explicit_revises = bool(item.get("revises_existing")) or bool(sv.get("revises_existing"))
            if explicit_revises and not item.get("revises_existing"):
                item["revises_existing"] = True

            existing = bb.active_t1_by_key(fkey)
            if existing is not None:
                same_time = (
                    (item.get("time_start") == existing.time_start)
                    and (item.get("time_end") == existing.time_end)
                )
                same_core = (
                    same_time
                    and (item.get("entity") == existing.entity)
                    and (item.get("location") == existing.location)
                )
                same_summary = str(item.get("value_summary", "")).strip() == existing.value_summary.strip()
                if same_core and same_summary:
                    continue
                # Skip harmless duplicate restatements (e.g., wrap-up steps re-mentioning an unchanged T1 fact)
                if (
                    not explicit_revises
                    and same_core
                    and (fkey != "vault_open_mode" or sv == (existing.structured_value or {}))
                ):
                    continue
                involved = [existing.fact_id]
                excerpts = bb.get_excerpts_for_ids(involved)
                excerpts.append(
                    {
                        "id": doc_id,
                        "tier": "NEW_RAW_DOC",
                        "step": step,
                        "text": doc_text,
                    }
                )
                revision_conflicts.append(
                    ConflictEvent(
                        conflict_id=self._next_cid(),
                        step=step,
                        conflict_type="t1_revision",
                        severity="hard",
                        description=(
                            f"Step {step} 提议修订 T1 事实 `{fkey}`："
                            f"旧值 [{existing.fact_id} v{existing.version}] = {existing.value_summary} "
                            f"({existing.time_start}-{existing.time_end}) -> "
                            f"新值 = {item.get('value_summary')} ({item.get('time_start')}-{item.get('time_end')})"
                        ),
                        involved_ids=involved,
                        involved_entities=[e for e in [existing.entity, item.get("entity")] if e],
                        proposed_payload=item,
                        raw_excerpts=excerpts,
                    )
                )
            else:
                clean_new.append(item)

        return clean_new, revision_conflicts

    def detect_conflicts(
        self,
        bb: TieredProvenanceBlackboard,
        new_claims: List[TestimonyClaim],
        new_facts: List[RevisableFact],
        step: int,
    ) -> List[ConflictEvent]:
        """Detect hard physical transit violations, same-entity temporal overlaps, and direct fact contradictions."""
        conflicts: List[ConflictEvent] = []
        seen_pairs = set()

        # 1. Gather transit rules from T0
        transit_rules = [
            r for r in bb.t0_rules.values()
            if r.rule_type == "transit_min_minutes"
        ]

        # Build timeline events from ACTIVE T1 facts and non-REFUTED T2 claims with location + time
        def make_event(item_id: str, tier: str, entity: Optional[str], loc: Optional[str], ts: Optional[str], te: Optional[str], desc: str, item_step: int):
            s_min = parse_hhmm(ts)
            e_min = parse_hhmm(te) if te else s_min
            if not entity or not loc or s_min is None:
                return None
            if e_min is None or e_min < s_min:
                e_min = s_min
            return {
                "id": item_id,
                "tier": tier,
                "entity": entity,
                "building": normalize_building(loc, bb.zone_keywords),
                "location": loc,
                "start": s_min,
                "end": e_min,
                "ts": ts,
                "te": te or ts,
                "desc": desc,
                "step": item_step,
            }

        events = []
        for f in bb.active_t1_facts():
            if _is_non_person_fact(f.fact_key):
                continue
            ev = make_event(f.fact_id, "T1", f.entity, f.location, f.time_start, f.time_end, f.value_summary, f.step)
            if ev:
                events.append(ev)
        for c in bb.t2_claims.values():
            if c.truth_status == "REFUTED":
                continue
            ev = make_event(c.claim_id, "T2", c.subject_entity, c.location, c.time_start, c.time_end, c.claim_text, c.step)
            if ev:
                events.append(ev)

        new_ids = {c.claim_id for c in new_claims} | {f.fact_id for f in new_facts}

        # Check pairs where at least one event was added in this step
        for i in range(len(events)):
            for j in range(i + 1, len(events)):
                a, b = events[i], events[j]
                if a["entity"] != b["entity"]:
                    continue
                if a["id"] not in new_ids and b["id"] not in new_ids:
                    continue
                if a["building"] == b["building"]:
                    continue
                pair_key = tuple(sorted((a["id"], b["id"])))
                if pair_key in seen_pairs:
                    continue

                # Case A: Direct temporal overlap in two different buildings
                if intervals_overlap(a["start"], a["end"], b["start"], b["end"]):
                    seen_pairs.add(pair_key)
                    involved = [a["id"], b["id"]]
                    conflicts.append(
                        ConflictEvent(
                            conflict_id=self._next_cid(),
                            step=step,
                            conflict_type="temporal_overlap",
                            severity="hard",
                            description=(
                                f"同人同时异地冲突：{a['entity']} 在 [{a['id']}]({a['tier']}) 记录于 "
                                f"{a['ts']}-{a['te']} 在 {a['location']}({a['building']})，同时在 [{b['id']}]({b['tier']}) "
                                f"记录于 {b['ts']}-{b['te']} 在 {b['location']}({b['building']})。"
                            ),
                            involved_ids=involved,
                            involved_entities=[a["entity"]],
                            raw_excerpts=bb.get_excerpts_for_ids(involved),
                        )
                    )
                    continue

                # Case B: T0 transit_min_minutes physical violation
                gap = interval_gap_minutes(a["start"], a["end"], b["start"], b["end"])
                for r in transit_rules:
                    loc_a = normalize_building(r.structured_params.get("loc_a", "A栋"), bb.zone_keywords)
                    loc_b = normalize_building(r.structured_params.get("loc_b", "B栋"), bb.zone_keywords)
                    min_min = int(r.structured_params.get("min_minutes", 12))
                    if {a["building"], b["building"]} == {loc_a, loc_b} and gap < min_min:
                        seen_pairs.add(pair_key)
                        involved = [r.rule_id, a["id"], b["id"]]
                        conflicts.append(
                            ConflictEvent(
                                conflict_id=self._next_cid(),
                                step=step,
                                conflict_type="transit_violation",
                                severity="hard",
                                description=(
                                    f"违反 T0 物理通行约束 [{r.rule_id}] (需>={min_min}分钟)：{a['entity']} "
                                    f"在 [{a['id']}] {a['ts']}-{a['te']} @{a['location']} 与 [{b['id']}] "
                                    f"{b['ts']}-{b['te']} @{b['location']} 之间仅间隔 {gap} 分钟。"
                                ),
                                involved_ids=involved,
                                involved_entities=[a["entity"]],
                                raw_excerpts=bb.get_excerpts_for_ids(involved),
                            )
                        )
                        break

        # 2. Check explicit claim-vs-fact contradictions (e.g. accusation against someone cleared by new log, or denial vs hardware log)
        active_vault_mode = bb.active_t1_by_key("vault_open_mode")
        active_crime_window = bb.active_t1_by_key("crime_window")

        for c in bb.t2_claims.values():
            if c.truth_status in ("REFUTED", "CORROBORATED"):
                continue
            # Check newly arrived accusation or action_denial or alibi_vouch against active T1 facts
            if c.claim_type == "action_denial" and active_vault_mode is not None:
                if c.claim_id in new_ids or active_vault_mode.fact_id in new_ids:
                    holder = active_vault_mode.structured_value.get("credential_holder")
                    # Also resolve implicit token/slot against extracted T1 credential registry facts
                    token_or_slot = str(active_vault_mode.structured_value.get("token_or_slot") or "").strip()
                    registry_ids: List[str] = []
                    if not holder and token_or_slot:
                        for rf in bb.active_t1_facts():
                            blob = f"{rf.value_summary} {rf.source_excerpt} {rf.structured_value}"
                            if token_or_slot in blob and rf.entity in bb.suspects:
                                holder = rf.entity
                                registry_ids.append(rf.fact_id)
                                break
                    if holder and holder == c.subject_entity:
                        involved = [active_vault_mode.fact_id, c.claim_id] + registry_ids
                        conflicts.append(
                            ConflictEvent(
                                conflict_id=self._next_cid(),
                                step=step,
                                conflict_type="claim_vs_fact",
                                severity="hard",
                                description=(
                                    f"证词否认与底层硬件日志及凭证登记表冲突：[{c.claim_id}] {c.speaker} 否认接触保险柜，"
                                    f"但 T1 硬件日志 [{active_vault_mode.fact_id}] 关联凭证 {token_or_slot or holder}。"
                                ),
                                involved_ids=involved,
                                involved_entities=[c.subject_entity],
                                raw_excerpts=bb.get_excerpts_for_ids(involved),
                            )
                        )

            if c.claim_type == "accusation":
                # If an ACTIVE T1 alibi/exit log clears the accused during active crime_window
                if active_crime_window:
                    cw_s = parse_hhmm(active_crime_window.time_start)
                    cw_e = parse_hhmm(active_crime_window.time_end)
                    outside_labels = {"B栋", "西翼"}
                    if bb.zone_keywords and bb.zone_keywords.get("outside_zone_label"):
                        outside_labels.add(str(bb.zone_keywords["outside_zone_label"]))
                    for f in bb.active_t1_facts():
                        if _is_non_person_fact(f.fact_key):
                            continue
                        if f.entity == c.subject_entity and normalize_building(f.location, bb.zone_keywords) in outside_labels:
                            fs, fe = parse_hhmm(f.time_start), parse_hhmm(f.time_end)
                            if (
                                cw_s is not None and cw_e is not None and fs is not None and fe is not None
                                and (f.fact_id in new_ids or c.claim_id in new_ids)
                                and intervals_overlap(cw_s, cw_e, fs, fe)
                            ):
                                pair_key = tuple(sorted((f.fact_id, c.claim_id)))
                                if pair_key not in seen_pairs:
                                    seen_pairs.add(pair_key)
                                    involved = [active_crime_window.fact_id, f.fact_id, c.claim_id]
                                    conflicts.append(
                                        ConflictEvent(
                                            conflict_id=self._next_cid(),
                                            step=step,
                                            conflict_type="claim_vs_fact",
                                            severity="hard",
                                            description=(
                                                f"指控证词与客观不在场日志冲突：[{c.claim_id}] 指控 {c.subject_entity}，"
                                                f"但 T1 客观日志 [{f.fact_id}] 显示其于 {f.time_start}-{f.time_end} 在 {f.location}。"
                                            ),
                                            involved_ids=involved,
                                            involved_entities=[c.subject_entity],
                                            raw_excerpts=bb.get_excerpts_for_ids(involved),
                                        )
                                    )

        # Deduplicate redundant same-step conflicts on the exact same (conflict_type, entity) to avoid duplicate arbiter calls
        deduped: List[ConflictEvent] = []
        seen_keys = set()
        for c in conflicts:
            key = (c.conflict_type, tuple(sorted(c.involved_entities)))
            if key in seen_keys:
                continue
            seen_keys.add(key)
            deduped.append(c)
        return deduped
