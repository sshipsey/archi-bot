"""Player groups for the overview: which slots belong to which player, per room.

Stored as JSON, keyed by archipelago.gg room id, so a new room starts with no groups:

    {"AbC123": [{"name": "Frank", "slots": ["Frank_Zelda", "Frank_Metroid"],
                 "discord": ["123456789012345678"]}, ...]}

"discord" lists the Discord user IDs who play the group's slots; it may be empty.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Group:
    name: str
    slots: tuple[str, ...]
    discord: tuple[str, ...] = ()


def groups_from_assignments(assignments: dict[str, str],
                            previous: list[Group] = ()) -> list[Group]:
    """Build groups from slot name -> player name; a blank player leaves the slot ungrouped.

    Groups come out sorted by name, and slots by name within each group. A group keeps the
    Discord users it had in `previous` under the same name.
    """
    discord_by_name = {g.name: g.discord for g in previous}
    by_player: dict[str, list[str]] = {}
    for slot, player in assignments.items():
        player = " ".join(player.split())
        if player:
            by_player.setdefault(player, []).append(slot)
    return [Group(name, tuple(sorted(slots, key=str.lower)), discord_by_name.get(name, ()))
            for name, slots in sorted(by_player.items(), key=lambda kv: kv[0].lower())]


class GroupStore:
    def __init__(self, path: str):
        self.path = path

    def _read(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return {}
        except (OSError, json.JSONDecodeError):
            log.exception("could not read player groups from %s; showing no groups", self.path)
            return {}
        return data if isinstance(data, dict) else {}

    def load(self, room_id: str) -> list[Group]:
        groups = []
        for entry in self._read().get(room_id, []):
            if isinstance(entry, dict) and isinstance(entry.get("name"), str):
                slots = tuple(s for s in entry.get("slots", []) if isinstance(s, str))
                users = tuple(str(u) for u in entry.get("discord", []) if str(u).isdigit())
                groups.append(Group(entry["name"], slots, users))
        return groups

    def save(self, room_id: str, groups: list[Group]) -> None:
        data = self._read()
        if groups:
            data[room_id] = [{"name": g.name, "slots": list(g.slots), "discord": list(g.discord)}
                             for g in groups]
        else:
            data.pop(room_id, None)
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, self.path)
