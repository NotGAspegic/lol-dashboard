"""Compact timeline data shared by match review and champion analytics."""
import json
import zlib


def summarize_events(payload):
    frames = payload.get("info", {}).get("frames") or []
    if not frames or not all(isinstance(f.get("events"), list) for f in frames):
        return None
    rows = []
    skills = {}
    for frame in frames:
        for event in frame["events"]:
            if not isinstance(event, dict) or not isinstance(event.get("timestamp"), int):
                continue
            at = event["timestamp"] // 1000
            kind = event.get("type")
            actor = event.get("killerId") or 0
            if kind == "CHAMPION_KILL" and event.get("victimId"):
                pos = event.get("position") or {}
                rows.append({"at": at, "kind": "death", "actor": actor, "victim": event["victimId"],
                                 "assists": event.get("assistingParticipantIds") or [],
                                 "x": pos.get("x"), "y": pos.get("y")})
            elif kind in ("ELITE_MONSTER_KILL", "BUILDING_KILL"):
                target = event.get("monsterSubType") or event.get("monsterType")
                team = event.get("killerTeamId")
                if kind == "BUILDING_KILL":
                    target = event.get("buildingType")
                    # teamId denotes the owner of the destroyed building.
                    team = {100: 200, 200: 100}.get(event.get("teamId"))
                if target:
                    rows.append({"at": at, "kind": "objective", "actor": actor, "team": team,
                                     "target": target, "lane": event.get("laneType")})
            elif (kind == "SKILL_LEVEL_UP" and event.get("levelUpType") == "NORMAL"
                  and event.get("skillSlot") in (1, 2, 3, 4) and event.get("participantId")):
                skills.setdefault(event["participantId"], []).append((event["timestamp"], event["skillSlot"]))
            elif kind in ("ITEM_PURCHASED", "ITEM_UNDO", "ITEM_SOLD") and event.get("participantId"):
                item = event.get("itemId") or event.get("beforeId") or event.get("afterId")
                if item:
                    action = {"ITEM_UNDO": "Undo", "ITEM_PURCHASED": "Bought", "ITEM_SOLD": "Sold"}
                    verb = "Undo sale" if kind == "ITEM_UNDO" and not event.get("beforeId") else action[kind]
                    rows.append({"at": at, "kind": "item", "actor": event["participantId"], "item": item, "action": verb})
    # One short sequence per player instead of a full event per point.
    for actor, points in skills.items():
        points.sort(key=lambda point: point[0])
        rows.append({"at": 0, "kind": "skills", "actor": actor, "order": [v for _, v in points]})
    return sorted(rows, key=lambda row: row["at"])


def encode_events(events):
    if events is None:
        return None
    return zlib.compress(json.dumps(events, separators=(",", ":")).encode())


def decode_events(data):
    return json.loads(zlib.decompress(data)) if data is not None else None


def with_fights(events, teams):
    """Estimate fights from nearby deaths involving at least two players per side."""
    if events is None:
        return None
    groups = []
    output = []
    for row in events:
        if row["kind"] == "skills":
            continue
        if row["kind"] == "objective":
            row = {**row, "team": row["team"] or teams.get(row["actor"])}
        if row["kind"] != "death":
            output.append(row)
            continue
        output.append({k: v for k, v in row.items() if k not in ("x", "y")})
        if row["x"] is None or row["y"] is None or not row["actor"]:
            continue
        for group in reversed(groups):
            last = group[-1]
            if (row["at"] - last["at"] <= 12 and row["at"] - group[0]["at"] <= 35
                    and (row["x"] - last["x"])**2 + (row["y"] - last["y"])**2 <= 2400**2):
                group.append(row)
                break
        else:
            groups.append([row])
    for group in groups:
        involved = {slot for e in group for slot in (e["actor"], e["victim"], *e["assists"])}
        if len(group) < 2 or any(sum(teams.get(i) == side for i in involved) < 2 for side in (100, 200)):
            continue
        output.append({"kind": "fight", "at": group[0]["at"], "end": group[-1]["at"],
                           "actors": sorted(involved),
                           "blue": sum(teams.get(e["actor"]) == 100 for e in group),
                           "red": sum(teams.get(e["actor"]) == 200 for e in group)})
    return sorted(output, key=lambda row: (row["at"], row["kind"] != "fight"))
