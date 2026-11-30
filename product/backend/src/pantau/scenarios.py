"""Inspectable institutional seat arithmetic; never a candidate win probability."""

from collections import Counter
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import Connection, text

from pantau.auth import connection
from pantau.data_studio import load_rows
from pantau.datasets_v2 import dataset, revision, scope
from pantau.errors import ApiError
from pantau.resources import create_resource
from pantau.schemas import Input

router = APIRouter(prefix="/v1/projects/{project_id}")


class Scenario(Input):
    name: str = Field(min_length=1, max_length=100)
    dataset_id: UUID
    revision_id: UUID
    assignments: dict[str, str] = Field(default_factory=dict)
    target_a: str = Field("Kandidat A", min_length=1, max_length=100)
    target_b: str = Field("Kandidat B", min_length=1, max_length=100)
    uncommitted: str = Field("Uncommitted", min_length=1, max_length=100)
    uncommitted_share_to_a: float = Field(0.5, ge=0, le=1)


def evaluate(rows, body):
    if len(body.assignments) > 1000 or len({body.target_a, body.target_b, body.uncommitted}) != 3:
        raise ApiError(422, "INVALID_SCENARIO", "Target berbeda dan maksimal 1.000 override institusi.")
    observed, scenario = Counter(), Counter()
    ids, records = set(), []
    for row in rows:
        key = row.get("institution_id")
        seats = row.get("seats")
        try:
            if (
                not isinstance(key, str)
                or key in ids
                or isinstance(seats, bool)
                or int(seats) != float(seats)
                or not 0 <= int(seats) <= 10000
            ):
                raise ValueError
            if row.get("entity") not in {body.target_a, body.target_b, body.uncommitted}:
                raise ValueError
            assigned = body.assignments.get(key, row["entity"])
            if assigned not in {body.target_a, body.target_b, body.uncommitted}:
                raise ValueError
        except (ValueError, TypeError, OverflowError):
            raise ApiError(
                422,
                "INVALID_INSTITUTION_DATA",
                "Dataset memerlukan institution_id unik, seats bilangan bulat non-negatif, "
                "dan entity yang sesuai target/uncommitted.",
            ) from None
        ids.add(key)
        observed[row["entity"]] += int(seats)
        scenario[assigned] += int(seats)
        records.append(
            {
                "institution_id": key,
                "seats": int(seats),
                "source_assignment": row["entity"],
                "scenario_assignment": assigned,
                "verification_status": row.get("verification_status", "unverified_source_declaration"),
            }
        )
    if set(body.assignments) - ids:
        raise ApiError(
            422, "UNKNOWN_INSTITUTION", "Override mengacu ke institusi yang tidak ada pada revisi ini."
        )
    uncommitted = scenario[body.uncommitted]
    sensitivity = []
    for percent in range(0, 101, 10):
        a = round(uncommitted * percent / 100)
        sensitivity.append(
            {
                "assumed_share_to_a": percent / 100,
                "target_a": scenario[body.target_a] + a,
                "target_b": scenario[body.target_b] + uncommitted - a,
            }
        )
    a = round(uncommitted * body.uncommitted_share_to_a)
    return {
        "source_seats": dict(observed),
        "configured_seats": dict(scenario),
        "hypothetical_allocation": {
            body.target_a: scenario[body.target_a] + a,
            body.target_b: scenario[body.target_b] + uncommitted - a,
        },
        "total_seats": sum(observed.values()),
        "uncommitted_seats": uncommitted,
        "sensitivity": sensitivity,
        "records": records[:1000],
        "records_truncated": len(records) > 1000,
        "assumptions": {
            "uncommitted_share_to_a": body.uncommitted_share_to_a,
            "allocation_method": "rounded_seat_arithmetic",
            "record_status_basis": "source_declaration_not_independent_verification",
        },
        "limitations": [
            "Hypothetical scenario, not observed institutional support or an election outcome.",
            "No winning probability is estimated.",
            "Public sentiment cannot establish institutional votes.",
        ],
    }


@router.post("/scenarios/preview")
@router.post("/scenarios", status_code=201)
def scenario(
    project_id: UUID,
    body: Scenario,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    _, d = dataset(conn, request, project_id, body.dataset_id)
    r = revision(conn, d["id"], body.revision_id)
    result = evaluate(load_rows(conn, r["id"]), body) | {
        "dataset_id": str(d["id"]),
        "revision_id": str(r["id"]),
        "checksum": r["checksum"],
        "is_synthetic": d["is_synthetic"],
    }
    if request.url.path.endswith("/preview"):
        return result
    rid = create_resource(
        conn,
        request,
        project_id,
        "scenario",
        body.name,
        {"inputs": body.model_dump(mode="json"), "computed": result},
    )
    return {"id": rid, **result}


@router.get("/scenarios")
def listing(project_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")):
    scope(conn, request, project_id)
    return [
        dict(r)
        for r in conn.execute(
            text(
                "SELECT * FROM project_resources WHERE project_id=:p AND kind='scenario' AND "
                "archived_at IS NULL ORDER BY updated_at DESC LIMIT 100"
            ),
            {"p": project_id},
        ).mappings()
    ]
