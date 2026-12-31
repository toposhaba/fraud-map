#!/usr/bin/env python3
"""Seed normalized Tier 1 US childcare facilities and 51 state summaries into Firestore.

Uses Firestore REST API `:commit` with gcloud's active access token and
`X-Goog-User-Project` header so it works cleanly in both local and remote environments.

Facilities dropped from the dataset stay in Firestore (and on the public map) until removed:
  --list-stale   read-only: report live facilities that are not in the local dataset
  --prune        after seeding, permanently delete those stale facilities
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any


def to_fs_value(val: Any) -> dict[str, Any]:
    if val is None:
        return {"nullValue": None}
    if isinstance(val, bool):
        return {"booleanValue": val}
    if isinstance(val, int):
        return {"integerValue": str(val)}
    if isinstance(val, float):
        return {"doubleValue": val}
    if isinstance(val, str):
        return {"stringValue": val}
    if isinstance(val, list):
        return {"arrayValue": {"values": [to_fs_value(x) for x in val]}}
    if isinstance(val, dict):
        return {"mapValue": {"fields": {str(k): to_fs_value(v) for k, v in val.items()}}}
    return {"stringValue": str(val)}


def commit_batch(
    project_id: str,
    database_id: str,
    token: str,
    writes: list[dict[str, Any]],
) -> None:
    url = f"https://firestore.googleapis.com/v1/projects/{project_id}/databases/{database_id}/documents:commit"
    payload = json.dumps({"writes": writes}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "X-Goog-User-Project": project_id,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        if resp.status >= 300:
            raise RuntimeError(f"Firestore commit failed with status {resp.status}")


def list_live_ids(project_id: str, database_id: str, collection: str) -> set[str]:
    """Return every document ID in a publicly readable collection."""
    url = f"https://firestore.googleapis.com/v1/projects/{project_id}/databases/{database_id}/documents:runQuery"
    query = {"structuredQuery": {"from": [{"collectionId": collection}], "select": {"fields": [{"fieldPath": "__name__"}]}}}
    req = urllib.request.Request(
        url, data=json.dumps(query).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        rows = json.loads(resp.read().decode("utf-8"))
    return {row["document"]["name"].rsplit("/", 1)[-1] for row in rows if "document" in row}


def find_stale_ids(live_ids: set[str], dataset_ids: set[str]) -> list[str]:
    """IDs to prune. Refuses when the local dataset looks truncated rather than wiping the live map."""
    stale = sorted(live_ids - dataset_ids)
    if len(stale) > len(live_ids) / 2:
        raise RuntimeError(
            f"Refusing to prune: {len(stale)} of {len(live_ids)} live facilities are missing locally; "
            "the local dataset looks incomplete."
        )
    return stale


def main() -> None:
    parser = argparse.ArgumentParser(description="Publish the local dataset to Firestore.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list-stale", action="store_true", help="Report stale live facilities and exit (read-only)")
    mode.add_argument("--prune", action="store_true", help="Permanently delete stale live facilities after seeding")
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[1]
    cfg = json.loads((root / "firebase-applet-config.json").read_text(encoding="utf-8"))
    project_id = cfg["projectId"]
    database_id = cfg["firestoreDatabaseId"]

    facilities = json.loads((root / "data" / "tier1_facilities.json").read_text(encoding="utf-8"))
    summaries = json.loads((root / "data" / "state_summaries.json").read_text(encoding="utf-8"))

    dataset_ids = {item["id"] for item in facilities}
    if args.list_stale:
        stale = find_stale_ids(list_live_ids(project_id, database_id, "facilities"), dataset_ids)
        print(f"{len(stale)} live facilities are not in the local dataset:")
        for fid in stale:
            print(f"  {fid}")
        return

    # Check before writing so a truncated dataset is never published with --prune.
    stale = find_stale_ids(list_live_ids(project_id, database_id, "facilities"), dataset_ids) if args.prune else []

    token = subprocess.check_output(["gcloud", "auth", "print-access-token", "--quiet"], text=True).strip()
    if not token:
        print("Error: unable to obtain gcloud access token.", file=sys.stderr)
        sys.exit(1)

    doc_prefix = f"projects/{project_id}/databases/{database_id}/documents"

    def chunk_and_commit(collection: str, items: list[dict[str, Any]], id_field: str) -> None:
        batch_size = 150
        for i in range(0, len(items), batch_size):
            chunk = items[i : i + batch_size]
            writes = [
                {
                    "update": {
                        "name": f"{doc_prefix}/{collection}/{item[id_field]}",
                        "fields": {k: to_fs_value(v) for k, v in item.items()},
                    }
                }
                for item in chunk
            ]
            commit_batch(project_id, database_id, token, writes)
            print(f"  Committed {collection}: {min(i + batch_size, len(items))}/{len(items)}")

    print(f"Seeding Firestore database '{database_id}' in project '{project_id}'...")
    chunk_and_commit("stateStats", summaries, "state")
    chunk_and_commit("facilities", facilities, "id")
    for i in range(0, len(stale), 150):
        chunk = stale[i : i + 150]
        commit_batch(project_id, database_id, token, [{"delete": f"{doc_prefix}/facilities/{fid}"} for fid in chunk])
        print(f"  Pruned stale facilities: {min(i + 150, len(stale))}/{len(stale)}")
    print("Seeding complete!")


if __name__ == "__main__":
    main()
