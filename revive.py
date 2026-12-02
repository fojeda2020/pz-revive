#!/usr/bin/env python3
"""
pz-revive: bring a dead Project Zomboid (Build 42) character back to life.

Usage:
    Drag players.db onto revive.bat (Windows), or run:
        python revive.py "C:\\Users\\<you>\\Zomboid\\Saves\\Sandbox\\<save>\\players.db"

Options:
    --dry-run   Show what would change, write nothing.
    --yes       Do not ask for confirmation.
    --force     Run even if the save's world version has not been tested.

Only uses the Python standard library. Always makes a backup before writing.
https://github.com/fojeda2020/pz-revive
"""
import os
import shutil
import sqlite3
import struct
import sys
import time

VERSION = "1.0.0"
ISSUES_URL = "https://github.com/fojeda2020/pz-revive/issues"

# worldversion values this tool has been tested against.
TESTED_WORLD_VERSIONS = {251}

# Body parts in save order (BodyPartType enum order).
PARTS = [
    "Hand_L", "Hand_R", "ForeArm_L", "ForeArm_R", "UpperArm_L", "UpperArm_R",
    "Torso_Upper", "Torso_Lower", "Head", "Neck", "Groin",
    "UpperLeg_L", "UpperLeg_R", "LowerLeg_L", "LowerLeg_R", "Foot_L", "Foot_R",
]

# BodyPartType damageModifier values. The game computes
#   overall = 100 - min(100, sum((100 - part.health) * modifier))
# on load, and a result of 0 kills the character on the first frame.
DAMAGE_MODIFIER = {
    "Hand_L": .1, "Hand_R": .1, "ForeArm_L": .2, "ForeArm_R": .2,
    "UpperArm_L": .3, "UpperArm_R": .3, "Torso_Upper": .35, "Torso_Lower": .4,
    "Head": .6, "Neck": .7, "Groin": .4, "UpperLeg_L": .3, "UpperLeg_R": .3,
    "LowerLeg_L": .2, "LowerLeg_R": .2, "Foot_L": .2, "Foot_R": .2,
}

FLAG_NAMES = ["cut", "bitten", "scratched", "bandaged", "bleeding",
              "deepWounded", "fakeInfected", "infected"]

# Fields cleared by the "wounds" fix. All are fixed-size, so the blob
# length never changes.
CLEAR_BYTES = {"cut", "bitten", "scratched", "bleeding", "deepWounded",
               "fakeInfected", "infected", "haveGlass", "haveBullet",
               "needBurnWash"}
CLEAR_FLOATS = {"cutTime", "biteTime", "scratchTime", "bleedingTime",
                "deepWoundTime", "fractureTime", "burnTime", "cutTime2",
                "woundInfectionLevel", "additionalPain"}


class ParseError(Exception):
    pass


class Reader:
    def __init__(self, buf, offset):
        self.b = buf
        self.o = offset
        self.fields = []  # (name, offset, kind, value)

    def _need(self, n):
        if self.o + n > len(self.b):
            raise ParseError("ran off end of data")

    def byte(self, name, max_value=1):
        self._need(1)
        v = self.b[self.o]
        if v > max_value:
            raise ParseError(name)
        self.fields.append((name, self.o, "b", v))
        self.o += 1
        return v

    def flt(self, name, lo=-1e9, hi=1e9):
        self._need(4)
        v = struct.unpack(">f", self.b[self.o:self.o + 4])[0]
        if v != v or not (lo <= v <= hi):  # NaN or out of range
            raise ParseError(name)
        self.fields.append((name, self.o, "f", v))
        self.o += 4
        return v

    def int_(self, name):
        self._need(4)
        v = struct.unpack(">i", self.b[self.o:self.o + 4])[0]
        self.fields.append((name, self.o, "i", v))
        self.o += 4
        return v

    def string(self, name):
        self._need(2)
        n = struct.unpack(">H", self.b[self.o:self.o + 2])[0]
        if n > 200:
            raise ParseError(name)
        self._need(2 + n)
        raw = bytes(self.b[self.o + 2:self.o + 2 + n])
        try:
            v = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise ParseError(name)
        if any(ord(ch) < 32 for ch in v):
            raise ParseError(name)
        self.fields.append((name, self.o, "s", v))
        self.o += 2 + n
        return v


def parse_body_damage(buf, start):
    """Parse BodyDamage.save() output starting at `start`. Raises ParseError."""
    r = Reader(buf, start)
    for p in PARTS:
        flags = {n: r.byte(f"{p}.{n}") for n in FLAG_NAMES}
        r.flt(f"{p}.health", 0.0, 100.0001)
        if flags["bandaged"]:
            r.flt(f"{p}.bandageLife")
        if r.byte(f"{p}.infectedWound"):
            r.flt(f"{p}.woundInfectionLevel")
        for n in ["cutTime", "biteTime", "scratchTime", "bleedingTime",
                  "alcoholLevel", "additionalPain", "deepWoundTime"]:
            r.flt(f"{p}.{n}")
        for n in ["haveGlass", "getBandageXp", "stitched"]:
            r.byte(f"{p}.{n}")
        r.flt(f"{p}.stitchTime")
        r.byte(f"{p}.getStitchXp")
        r.byte(f"{p}.getSplintXp")
        r.flt(f"{p}.fractureTime")
        if r.byte(f"{p}.splint"):
            r.flt(f"{p}.splintFactor")
        r.byte(f"{p}.haveBullet")
        r.flt(f"{p}.burnTime")
        r.byte(f"{p}.needBurnWash")
        r.flt(f"{p}.lastTimeBurnWash")
        r.string(f"{p}.splintItem")
        r.string(f"{p}.bandageType")
        for n in ["cutTime2", "wetness", "stiffness", "comfrey", "garlic", "plantain"]:
            r.flt(f"{p}.{n}")
    r.flt("catchACold")
    r.byte("hasCold")
    r.flt("coldStrength")
    r.int_("timeToSneeze")
    r.byte("reduceFakeInfection")
    for n in ["healthFromFoodTimer", "painReduction", "coldReduction",
              "infectionTime", "infectionMortalityDuration", "coldDamageStage"]:
        r.flt(n)
    # The two Stats floats right before BodyDamage are ZOMBIE_FEVER and
    # ZOMBIE_INFECTION (end of Stats.ORDERED_STATS). Both live in 0..100.
    for off in (start - 8, start - 4):
        if off < 0:
            raise ParseError("no stats before body damage")
        v = struct.unpack(">f", buf[off:off + 4])[0]
        if v != v or not (0.0 <= v <= 100.0001):
            raise ParseError("stats sanity")
    return r


def locate_body_damage(buf):
    """Scan the whole blob. Exactly one valid start is required."""
    hits = []
    for s in range(8, len(buf) - 200):
        try:
            hits.append((s, parse_body_damage(buf, s)))
        except ParseError:
            pass
        if len(hits) > 1:
            break
    if len(hits) != 1:
        return None, None
    return hits[0]


def overall_health(reader):
    dmg = 0.0
    for name, _, _, v in reader.fields:
        if name.endswith(".health"):
            dmg += (100.0 - v) * DAMAGE_MODIFIER[name.split(".")[0]]
    return 100.0 - min(dmg, 100.0)


def describe(reader, buf, start):
    f = {n: v for n, _, _, v in reader.fields}
    infection = struct.unpack(">f", buf[start - 4:start])[0]
    wounds = []
    for p in PARTS:
        w = [n for n in ("bitten", "scratched", "cut", "bleeding", "deepWounded", "infected")
             if f.get(f"{p}.{n}")]
        if f.get(f"{p}.fractureTime", 0) > 0:
            w.append("fracture")
        if f.get(f"{p}.burnTime", 0) > 0:
            w.append("burn")
        if w:
            wounds.append(f"{p}: {', '.join(w)}")
    lines = [
        f"  Overall health on load : {overall_health(reader):.1f} / 100"
        + ("   <-- why the character dies on frame 1" if overall_health(reader) <= 0 else ""),
        f"  Zombie infection       : {infection:.1f}",
        f"  Infection timer        : {'running' if f['infectionTime'] >= 0 else 'off'}",
        "  Lowest body parts      : " + ", ".join(
            f"{p} {f[p + '.health']:.0f}" for p in sorted(PARTS, key=lambda p: f[p + '.health'])[:4]),
        "  Wounds                 : " + ("; ".join(wounds) if wounds else "none"),
    ]
    return "\n".join(lines)


def patch(buf, start, reader):
    b = bytearray(buf)
    struct.pack_into(">f", b, start - 8, 0.0)  # ZOMBIE_FEVER
    struct.pack_into(">f", b, start - 4, 0.0)  # ZOMBIE_INFECTION
    for name, off, kind, _ in reader.fields:
        leaf = name.split(".")[-1]
        if leaf == "health" and "." in name:
            struct.pack_into(">f", b, off, 100.0)
        elif kind == "b" and leaf in CLEAR_BYTES:
            b[off] = 0
        elif kind == "f" and leaf in CLEAR_FLOATS:
            struct.pack_into(">f", b, off, 0.0)
        elif name in ("infectionTime", "infectionMortalityDuration"):
            struct.pack_into(">f", b, off, -1.0)
    return bytes(b)


def ask(prompt):
    try:
        return input(prompt).strip()
    except EOFError:
        return ""


def fail(msg):
    print(f"\nERROR: {msg}")
    print(f"Nothing was changed. If this looks like a game update broke the tool,\n"
          f"please open an issue at {ISSUES_URL} and include your game version.")
    return 1


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    opts = {a for a in argv[1:] if a.startswith("--")}
    dry, yes, force = "--dry-run" in opts, "--yes" in opts, "--force" in opts

    print(f"pz-revive {VERSION}\n")
    path = args[0] if args else ask("Path to players.db (or drag the file here): ").strip('"')
    if not path or not os.path.isfile(path):
        return fail(f"File not found: {path!r}")
    if os.path.basename(path).lower() != "players.db":
        print("Warning: the file is not named players.db. Continuing anyway.")

    con = sqlite3.connect(path)
    cur = con.cursor()
    tables = {r[0] for r in cur.execute("select name from sqlite_master where type='table'")}
    rows = []
    for t in ("localPlayers", "networkPlayers"):
        if t in tables:
            for rid, name, wv, dead in cur.execute(f"select id, name, worldversion, isDead from {t}"):
                rows.append((t, rid, name, wv, dead))
    if not rows:
        return fail("No characters found in this file.")

    dead = [r for r in rows if r[4]]
    pool = dead or rows
    if not dead:
        print("No character is marked dead. Listing all characters instead.")
    if len(pool) == 1:
        choice = pool[0]
    else:
        for i, r in enumerate(pool, 1):
            print(f"  {i}. {r[2]}  ({r[0]} id {r[1]}, {'dead' if r[4] else 'alive'})")
        n = ask("Which character? Number: ")
        if not n.isdigit() or not 1 <= int(n) <= len(pool):
            return fail("No valid character chosen.")
        choice = pool[int(n) - 1]
    table, rid, name, wv, is_dead = choice
    print(f"Character: {name}  (world version {wv})")

    if wv not in TESTED_WORLD_VERSIONS and not force:
        return fail(f"World version {wv} has not been tested (tested: "
                    f"{sorted(TESTED_WORLD_VERSIONS)}). Re-run with --force to try anyway;\n"
                    f"the tool will still refuse to write if the data doesn't parse cleanly.")

    blob = cur.execute(f"select data from {table} where id=?", (rid,)).fetchone()[0]
    start, reader = locate_body_damage(blob)
    if start is None:
        return fail("Could not find exactly one body-damage section in the save. "
                    "The save format may have changed.")

    print("\nCurrent state:")
    print(describe(reader, blob, start))
    print("\nPlanned changes:")
    print("  - Mark character alive (isDead = 0)")
    print("  - All 17 body parts to 100 health")
    print("  - Zombie infection and fever to 0, infection timers off")
    print("  - Clear bites, scratches, cuts, bleeding, deep wounds, fractures, burns, glass, bullets")

    new_blob = patch(blob, start, reader)
    s2, r2 = locate_body_damage(new_blob)
    if s2 != start or overall_health(r2) < 100.0 or len(new_blob) != len(blob):
        return fail("Self-check after patching failed.")

    if dry:
        print("\nDry run: nothing written.")
        return 0
    if not yes and ask("\nApply these changes? Make sure the game is closed. [y/N]: ").lower() != "y":
        print("Cancelled. Nothing written.")
        return 0

    con.close()
    backup = f"{path}.backup-{time.strftime('%Y%m%d-%H%M%S')}"
    shutil.copy2(path, backup)
    print(f"Backup saved: {backup}")

    con = sqlite3.connect(path)
    cur = con.cursor()
    try:
        cur.execute(f"update {table} set data=?, isDead=0 where id=?", (new_blob, rid))
        con.commit()
        ok = cur.execute("pragma integrity_check").fetchone()[0] == "ok"
        saved = cur.execute(f"select data, isDead from {table} where id=?", (rid,)).fetchone()
        ok = ok and saved[0] == new_blob and not saved[1]
    except sqlite3.Error as e:
        ok = False
        print(f"Database error: {e}")
    con.close()
    if not ok:
        shutil.copy2(backup, path)
        return fail("Verification after writing failed. The backup has been restored.")

    print(f"\nDone. {name} should load alive.")
    print("Recommended: load with -debug, turn on God Mode right away, then save after a minute.")
    print("A zombie copy of the character may be standing where they died.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
