#!/usr/bin/env python3
"""Validate the strength catalog (firewall), build taxonomy, and emit content-addressed
artifacts + manifest into dist/ (the static hosting payload)."""

import datetime
import hashlib
import json
import os
import re
import sys

from common import (
    CATALOG,
    DIST_DIR,
    VALID_DURATIONS,
    VALID_FOCUS,
    ap_key,
    dumbbell_load,
    fallback_workout_record,
    load_json,
    load_table,
    resolve,
    row_is_publishable_fallback,
    slugify,
    st_key,
    text_value,
    write_json,
)

SCHEMA_VERSION = 1

# Tables published as class records, with the column that holds each class's full move list.
CLASS_TABLES = (
    ("strength", "Strength", "Detailed Moves"),
    ("core", "Core", "WIP-Moves"),
)
# Well under each table's size, so an export that loses a table's rows fails instead of
# publishing without them.
CLASS_FLOORS = {"strength": 400, "core": 300}


def build_label_maps():
    """slug -> human label, from SeaTable option names."""
    t, kn, opts = load_table("Strength")
    m = {
        "muscleGroups": {},
        "equipment": {},
        "dumbbells": {},
        "bodyFocus": {},
        "trainers": {},
        "moves": {},
    }
    src = {
        "Muscle Groups": "muscleGroups",
        "Equipment": "equipment",
        "Dumbbells": "dumbbells",
        "Body Focus": "bodyFocus",
        "Trainer": "trainers",
        "Types of Moves": "moves",
    }
    for col, key in src.items():
        for _id, name in opts.get(col, {}).items():
            m[key][slugify(name)] = name
    return m


def firewall(cat):
    errs = []
    if len(cat) < 400:
        errs.append(f"volume collapse: only {len(cat)} records")
    ids = [r["id"] for r in cat]
    if len(ids) != len(set(ids)):
        errs.append("duplicate ids present")
    apple_ids = []
    for r in cat:
        m = re.search(r"/(\d{9,10})(?:\?|$)", r.get("appleUrl") or "")
        if m:
            apple_ids.append(m.group(1))
    if len(apple_ids) != len(set(apple_ids)):
        errs.append("duplicate Apple workout URLs present")
    for r in cat:
        w = r.get("id", "?")
        if not (
            re.fullmatch(r"\d{9,10}", r.get("id", ""))
            or re.fullmatch(r"seatable-[A-Za-z0-9_-]+", r.get("id", ""))
        ):
            errs.append(f"{w}: bad id")
        if r.get("appleUrl") and not r.get("appleUrl", "").startswith("https://fitness.apple.com/"):
            errs.append(f"{w}: bad appleUrl")
        if r.get("durationMinutes") not in VALID_DURATIONS:
            errs.append(f"{w}: bad duration {r.get('durationMinutes')}")
        if r["facets"].get("bodyFocus") not in VALID_FOCUS:
            errs.append(f"{w}: bad bodyFocus")
        if not r["facets"].get("muscleGroups"):
            errs.append(f"{w}: no muscleGroups")
        # moves may legitimately be empty: a freshly-added weekly workout is
        # published for its title/facets/link before its exercise list is
        # filled in (users can add moves manually in-app). The `moves` key is
        # still always emitted as a list, so the app decodes it fine.
    return errs


def add_alias(rec, alias):
    if rec.get("id") == alias:
        return
    aliases = rec.setdefault("aliases", [])
    if alias not in aliases:
        aliases.append(alias)


def apple_id_from_row(r, nk):
    m = re.search(r"/(\d{9,10})", r.get(nk["Link"]) or "")
    return m.group(1) if m else None


def build_complete_catalog(cat):
    t, kn, opts = load_table("Strength")
    nk = {v: k for k, v in kn.items()}
    consumed = set()

    linked_rows_by_id = {}
    for r in t["rows"]:
        apple_id = apple_id_from_row(r, nk)
        if apple_id:
            linked_rows_by_id.setdefault(apple_id, []).append(r)

    # Directly linked rows already represented by canonical Apple records.
    for rec in cat:
        if rec["id"] in linked_rows_by_id:
            for row in linked_rows_by_id[rec["id"]]:
                row_id = row["_id"]
                consumed.add(row_id)
                add_alias(rec, f"seatable-{row_id}")

    # Catalog records that are not directly linked still correspond to a
    # SeaTable row. Consume one matching SeaTable key for each so fallback
    # rows do not duplicate the same Apple IDs.
    unconsumed_by_key = {}
    for r in t["rows"]:
        if r["_id"] in consumed or apple_id_from_row(r, nk):
            continue
        unconsumed_by_key.setdefault(st_key(r, nk, opts), []).append(r)

    for rec in cat:
        if rec["id"] in linked_rows_by_id:
            continue
        cands = unconsumed_by_key.get(ap_key(rec), [])
        if cands:
            row_id = cands.pop(0)["_id"]
            consumed.add(row_id)
            add_alias(rec, f"seatable-{row_id}")

    fallback_rows = [
        r
        for r in t["rows"]
        if r["_id"] not in consumed and row_is_publishable_fallback(r, nk, opts)
    ]
    linked_fallbacks_by_id = {}
    fallbacks = []
    for r in fallback_rows:
        apple_id = apple_id_from_row(r, nk)
        if apple_id:
            linked_fallbacks_by_id.setdefault(apple_id, []).append(r)
        else:
            fallbacks.append(fallback_workout_record(r, nk, opts))
    for rows in linked_fallbacks_by_id.values():
        fallback = fallback_workout_record(rows[0], nk, opts)
        for row in rows:
            add_alias(fallback, f"seatable-{row['_id']}")
        fallbacks.append(fallback)
    complete = cat + fallbacks
    # Normalize the derived dumbbellLoad bucket on every record from its raw
    # `dumbbells` facet. enrich.py resumes historical records verbatim (without
    # recomputing facets), so this publish-time pass is what backfills the field
    # across the whole catalog — old, new, and fallback — idempotently.
    for rec in complete:
        facets = rec.get("facets") or {}
        facets["dumbbellLoad"] = dumbbell_load(facets.get("dumbbells"), workout_id=rec["id"])
    complete.sort(
        key=lambda r: (
            r.get("releaseDate") is None,
            r.get("releaseDate") or "",
            r.get("trainer") or "",
            r.get("episode") or 0,
            r.get("id") or "",
        ),
        reverse=True,
    )
    return complete, len(fallbacks)


def class_record(r, nk, opts, discipline, moves_field):
    """One class's community details for agents, or None when it can't be looked up.

    Consumers key on discipline + trainer + episode + release date, which Apple's workout page
    gives for any catalog ID, so rows without a Link still match. No shorter key is unique:
    Strength and Core number their episodes separately, and program workouts restart at 1.
    Fields other than the key are SeaTable labels, not slugs, and are omitted until the
    community fills them in.
    """
    trainer = slugify(resolve(r.get(nk["Trainer"]), opts.get("Trainer", {})))
    episode = r.get(nk["Ep"])
    duration = re.search(r"\d+", str(resolve(r.get(nk["Duration"]), opts.get("Duration", {}))))
    date = (r.get(nk["Date"]) or "")[:10]
    if not (trainer and isinstance(episode, int) and duration) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}", date
    ):
        return None
    record = {
        "discipline": discipline,
        "trainer": trainer,
        "episode": episode,
        "durationMinutes": int(duration.group()),
        "releaseDate": date,
    }
    apple_id = apple_id_from_row(r, nk)
    if apple_id:
        record["appleId"] = apple_id
    if "Body Focus" in nk:
        focus = resolve(r.get(nk["Body Focus"]), opts.get("Body Focus", {}))
        if focus:
            record["bodyFocus"] = focus
    for key, field in (("format", "Format"), ("moves", moves_field)):
        text = text_value(r.get(nk[field]))
        if text:
            record[key] = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    for key, field in (("moveTypes", "Types of Moves"), ("dumbbells", "Dumbbells")):
        labels = resolve(r.get(nk[field]), opts.get(field, {}))
        if labels:
            record[key] = labels
    return record


def build_classes():
    classes = []
    for discipline, table, moves_field in CLASS_TABLES:
        t, kn, opts = load_table(table)
        nk = {v: k for k, v in kn.items()}
        for r in t["rows"]:
            record = class_record(r, nk, opts, discipline, moves_field)
            if record:
                classes.append(record)
    classes.sort(
        key=lambda c: (c["releaseDate"], c["discipline"], c["trainer"], c["episode"]),
        reverse=True,
    )
    return classes


def classes_firewall(classes):
    counts = {discipline: 0 for discipline, _, _ in CLASS_TABLES}
    for c in classes:
        counts[c["discipline"]] += 1
    return [
        f"classes volume collapse: only {counts[discipline]} {discipline} records"
        for discipline, floor in CLASS_FLOORS.items()
        if counts[discipline] < floor
    ]


def used_taxonomy(cat, labels):
    """collect only slugs actually used, with labels (fallback: title-cased slug)."""
    used = {
        k: {} for k in ["bodyFocus", "muscleGroups", "equipment", "dumbbells", "trainers", "moves"]
    }

    def add(bucket, slug):
        if slug:
            used[bucket][slug] = labels[bucket].get(slug, slug.replace("-", " ").title())

    for r in cat:
        add("bodyFocus", r["facets"].get("bodyFocus"))
        add("trainers", r.get("trainer"))
        for x in r["facets"].get("muscleGroups", []):
            add("muscleGroups", x)
        for x in r["facets"].get("equipment", []):
            add("equipment", x)
        for x in r["facets"].get("dumbbells", []):
            add("dumbbells", x)
        for x in r.get("moves", []):
            add("moves", x)
    used = {k: dict(sorted(v.items())) for k, v in used.items()}
    used["disciplines"] = {"strength": "Strength"}
    return used


def write_addressed(dirpath, name, obj):
    body = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()
    h = hashlib.sha256(body).hexdigest()[:10]
    fname = f"{name}.{h}.json"
    with open(os.path.join(dirpath, fname), "wb") as f:
        f.write(body)
    return fname, h, len(body)


def main():
    cat = load_json(CATALOG)
    # Defensive: never publish Apple-copyrighted artwork URLs, even if an older
    # catalog cache still carries them. The app renders its own artwork.
    for r in cat:
        r.pop("imageTemplate", None)
    cat, fallback_count = build_complete_catalog(cat)
    classes = build_classes()
    errs = firewall(cat) + classes_firewall(classes)
    if errs:
        print("FIREWALL: HARD-FAIL — publishing nothing. Issues:")
        for e in errs[:20]:
            print("  -", e)
        sys.exit(1)
    print(
        f"FIREWALL: PASS ({len(cat)} strength records, {fallback_count} SeaTable fallback records)"
    )

    os.makedirs(DIST_DIR, exist_ok=True)
    labels = build_label_maps()
    tax = used_taxonomy(cat, labels)
    tax_file, tax_hash, tax_bytes = write_addressed(DIST_DIR, "taxonomy", tax)
    cat_file, cat_hash, cat_bytes = write_addressed(DIST_DIR, "strength", cat)
    classes_file, classes_hash, classes_bytes = write_addressed(DIST_DIR, "classes", classes)

    manifest = {
        "schemaVersion": SCHEMA_VERSION,
        "generatedAt": datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "catalogVersion": datetime.datetime.now(datetime.UTC).strftime("%Y.%W"),
        "taxonomy": {"file": tax_file, "sha256_10": tax_hash, "bytes": tax_bytes},
        "disciplines": [
            {
                "slug": "strength",
                "label": "Strength",
                "file": cat_file,
                "sha256_10": cat_hash,
                "count": len(cat),
                "bytes": cat_bytes,
            }
        ],
        # Strength and Core classes with their move lists where the community has them, for
        # services that look up one class. The GRYPD app doesn't read it, so it isn't bundled.
        "classes": {
            "file": classes_file,
            "sha256_10": classes_hash,
            "bytes": classes_bytes,
            "count": len(classes),
        },
    }
    write_json(os.path.join(DIST_DIR, "manifest.json"), manifest, indent=1)
    print("\nARTIFACTS written to dist/:")
    print("  manifest.json")
    print(f"  {cat_file}   ({len(cat)} workouts, {cat_bytes // 1024} KB)")
    print(f"  {classes_file}   ({len(classes)} classes, {classes_bytes // 1024} KB)")
    print(
        f"  {tax_file}   (muscle:{len(tax['muscleGroups'])} moves:{len(tax['moves'])} "
        f"trainers:{len(tax['trainers'])} focus:{len(tax['bodyFocus'])} "
        f"equip:{len(tax['equipment'])} dumbbells:{len(tax['dumbbells'])})"
    )


if __name__ == "__main__":
    main()
