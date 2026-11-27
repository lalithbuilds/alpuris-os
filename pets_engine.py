"""
pets_engine.py — GENESIS G3: household pets, the charm layer.

Zero-LLM reflex engine. Families adopt pets (Poisson-bounded); each pet is a
tiny state machine (mood cycle, feeding cost, aging, eventual death). Pet food
is a small recurring household cost; a death is a family mood event.

State: `pets` table (restart survivable). In-memory: family lookup only.
"""

from __future__ import annotations

import os
import random
import uuid
from typing import Any, Dict, List

SPECIES = {
    # species: (lifespan_years, monthly_cost_inr, name_pool)
    "Dog": (12.0, 1200.0, ["Simba", "Ruby", "Tiger", "Coco", "Bruno", "Moti", "Golu"]),
    "Cat": (14.0, 900.0, ["Mishti", "Shadow", "Bella", "Kalu", "Simba", "Misty"]),
    "Parrot": (20.0, 500.0, ["Mithu", "Greeny", "Chintu", "Raja"]),
    "Fish": (3.0, 200.0, ["Nemo", "Goldie", "Appu", "Silver"]),
    "Rabbit": (8.0, 400.0, ["Snowy", "Cotton", "Bunty", "Laddu"]),
}

MOODS = ["PLAYFUL", "SLEEPY", "HUNGRY", "ZOOMIES", "AFFECTIONATE", "CURIOUS"]


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


class PetsEngine:
    """Household pet lifecycle. Zero-LLM."""

    def __init__(self, world: Any):
        self.world = world
        self.store = getattr(world, "store", None)
        self.adopt_prob_per_family_window = _env_float("ALPURIS_PET_ADOPT_PROB", 0.05)
        self.max_pets_per_family = _env_int("ALPURIS_MAX_PETS_PER_FAMILY", 2)
        self.max_total_pets = _env_int("ALPURIS_MAX_TOTAL_PETS", 120)
        self.month_ticks = _env_int("ALPURIS_MONTH_TICKS", 96)
        self.pets: Dict[str, Dict[str, Any]] = {}
        self.events: List[Dict[str, Any]] = []
        self.adopted_total = 0
        self.lost_total = 0
        self._load_pets()

    # -- state ------------------------------------------------------------------

    def _load_pets(self) -> None:
        if not self.store:
            return
        try:
            for r in self.store.read_all("SELECT * FROM pets WHERE is_alive = 1"):
                self.pets[r["id"]] = dict(r)
        except Exception:
            pass

    def persist(self) -> None:
        if not self.store:
            return
        for pet in self.pets.values():
            self.store.enqueue_write(
                """INSERT INTO pets (id, species, name, family_id, mood, born_tick, is_alive, died_tick)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET mood=excluded.mood, is_alive=excluded.is_alive,
                       died_tick=excluded.died_tick""",
                (pet["id"], pet["species"], pet["name"], pet["family_id"], pet["mood"],
                 pet["born_tick"], pet["is_alive"], pet.get("died_tick")))

    # -- helpers -----------------------------------------------------------------

    def _families(self) -> List[Dict[str, Any]]:
        genesis = getattr(self.world, "genesis", None)
        if not genesis:
            return []
        return [f for f in genesis.families.values() if f.get("status") == "ACTIVE"]

    def _family_pet_count(self, family_id: str) -> int:
        return sum(1 for p in self.pets.values() if p["family_id"] == family_id)

    def _family_primary_earner(self, family: Dict[str, Any]) -> Optional[Any]:
        for mid in family.get("member_ids", []):
            p = self.world.personas.get(mid)
            if p is not None and not getattr(p, "is_minor", False):
                return p
        return None

    # -- window step ----------------------------------------------------------------

    def step(self) -> Dict[str, Any]:
        self.events = []
        adopted = self._adoptions()
        self._mood_cycle()
        self._feed_and_age()
        return {
            "adopted": adopted,
            "pets_alive": len(self.pets),
            "events": self.events[-10:],
        }

    def _adoptions(self) -> int:
        if len(self.pets) >= self.max_total_pets:
            return 0
        adopted = 0
        for family in self._families():
            if len(self.pets) >= self.max_total_pets:
                break
            if self._family_pet_count(family["id"]) >= self.max_pets_per_family:
                continue
            if random.random() < self.adopt_prob_per_family_window:
                earner = self._family_primary_earner(family)
                if earner is None:
                    continue
                species = random.choice(list(SPECIES.keys()))
                lifespan, monthly_cost, names = SPECIES[species]
                pet = {
                    "id": f"PET_{uuid.uuid4().hex[:10]}",
                    "species": species,
                    "name": random.choice(names),
                    "family_id": family["id"],
                    "mood": "PLAYFUL",
                    "born_tick": self.world.tick_count,
                    "is_alive": 1,
                    "died_tick": None,
                }
                self.pets[pet["id"]] = pet
                self.adopted_total += 1
                adopted += 1
                earner.perceive(f"Welcome home, {pet['name']} the {species.lower()}!",
                                stress_impact=-0.04)
                self.events.append({"type": "PET_ADOPTED", "species": species,
                                    "name": pet["name"], "family": family["id"]})
                if self.store:
                    self.store.log_event(self.world.tick_count, "PET_SHELTER", "Pet Shelter",
                                         "Community", "Bengaluru", f"{earner.name} adopted {pet['name']} the {species}", 0.3)
        return adopted

    def _mood_cycle(self) -> None:
        for pet in self.pets.values():
            if random.random() < 0.35:
                pet["mood"] = random.choice(MOODS)

    def _feed_and_age(self) -> None:
        """Monthly food cost on the family earner; aging; death of old age."""
        genesis = getattr(self.world, "genesis", None)
        if genesis is None:
            return
        if self.world.tick_count % max(1, self.month_ticks) != 0:
            return
        bio_year_ticks = getattr(genesis.cfg, "bio_year_ticks", 96)
        for pet in list(self.pets.values()):
            if not pet["is_alive"]:
                continue
            family = genesis.families.get(pet["family_id"]) or {}
            earner = self._family_primary_earner(family)
            if earner is not None:
                cost = SPECIES.get(pet["species"], (10, 600.0, []))[1]
                earner.wallet_inr = round(max(0.0, getattr(earner, "wallet_inr", 0.0) - cost), 2)
            age_years = (self.world.tick_count - pet["born_tick"]) / max(1, bio_year_ticks)
            lifespan = SPECIES.get(pet["species"], (12.0,))[0]
            if age_years >= lifespan or (age_years > lifespan * 0.85 and random.random() < 0.15):
                pet["is_alive"] = 0
                pet["died_tick"] = self.world.tick_count
                self.lost_total += 1
                if earner is not None:
                    earner.perceive(f"{pet['name']} the {pet['species'].lower()} passed away. Rest well, friend.",
                                    stress_impact=0.2)
                self.events.append({"type": "PET_PASSED", "name": pet["name"],
                                    "species": pet["species"]})
                self.pets.pop(pet["id"], None)
                if self.store:
                    self.store.log_event(self.world.tick_count, "PET_MEMORIAL", "Pet Memorial",
                                         "Community", "Bengaluru", f"{pet['name']} the {pet['species']} is remembered", 0.2)

    def metrics(self) -> Dict[str, Any]:
        by_species: Dict[str, int] = {}
        for p in self.pets.values():
            by_species[p["species"]] = by_species.get(p["species"], 0) + 1
        return {
            "pets_alive": len(self.pets),
            "pets_by_species": by_species,
            "pets_adopted_total": self.adopted_total,
            "pets_lost_total": self.lost_total,
        }
