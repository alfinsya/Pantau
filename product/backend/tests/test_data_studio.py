"""TEST_ONLY: raw immutability, computed EDA and hostile transformation inputs."""

import io
import json

import pytest

from pantau.errors import ApiError
from pantau.preparation import apply_steps


@pytest.mark.parametrize(
    "step,expected",
    [
        ({"operation": "fill_missing", "column": "x", "options": {"method": "mean"}}, 2),
        ({"operation": "fill_missing", "column": "x", "value": 9}, 9),
        ({"operation": "replace", "column": "x", "value": 9, "options": {"old": 1}}, 9),
        ({"operation": "calculate", "column": "new", "value": "y * 2 + 1"}, 21),
        ({"operation": "normalize", "column": "y"}, 0),
        ({"operation": "standardize", "column": "y"}, pytest.approx(-1.224744871)),
    ],
)
def test_operations(step, expected):
    rows = [{"x": 1, "y": 10}, {"x": None, "y": 20}, {"x": 3, "y": 30}]
    output, history = apply_steps(rows, [step])
    key = (
        "new"
        if step["operation"] == "calculate"
        else ("y" if step["operation"] in {"normalize", "standardize"} else "x")
    )
    i = 1 if step["operation"] == "fill_missing" else 0
    assert output[i][key] == expected
    assert rows[1]["x"] is None
    assert history[0]["input_rows"] == 3


def test_pipeline_join_encode_aggregate_and_rejections():
    output, _ = apply_steps(
        [{"id": 1, "c": "a"}, {"id": 2, "c": "b"}],
        [
            {"operation": "join", "column": "id", "options": {"key": "id"}},
            {"operation": "cast", "column": "v", "value": "number"},
            {"operation": "filter", "column": "v", "value": 3, "options": {"operator": "gt"}},
        ],
        [{"id": 1, "v": "2"}, {"id": 2, "v": "4"}],
    )
    assert len(output) == 1 and output[0]["v"] == 4
    encoded, _ = apply_steps(
        [{"c": "b"}, {"c": "a"}], [{"operation": "encode", "column": "c", "options": {"method": "onehot"}}]
    )
    assert encoded == [{"c_a": 0, "c_b": 1}, {"c_a": 1, "c_b": 0}]
    grouped, _ = apply_steps(
        [{"c": "a", "v": 2}, {"c": "a", "v": 3}],
        [{"operation": "aggregate", "column": "c", "options": {"metric": "v", "method": "sum"}}],
    )
    assert grouped == [{"c": "a", "v": 5}]
    for expression in ["__import__('os').system('echo leak')", "x ** 999999", "x / 0"]:
        with pytest.raises(ApiError):
            apply_steps([{"x": 1}], [{"operation": "calculate", "column": "z", "value": expression}])
    with pytest.raises(ApiError):
        apply_steps([{"is_synthetic": True}], [{"operation": "drop_column", "column": "is_synthetic"}])


def test_studio_end_to_end_authorization_and_lifecycle(context, workspace):
    _, clients, _, _, _ = context
    c = clients["owner"]
    p = c.post("/v1/projects", json={"workspace_id": workspace, "name": "TEST_ONLY Studio"}).json()["id"]
    root = f"/v1/projects/{p}/datasets"
    rows = [
        {
            "x": i,
            "y": i * 2,
            "group": "a" if i < 5 else "b",
            "latitude": -6.2,
            "longitude": 106.8,
            "province": "DKI Jakarta",
            "sentiment": "positive" if i < 7 else "negative",
        }
        for i in range(10)
    ]
    rows[2]["x"] = None
    upload = c.post(
        root + "/import", files={"file": ("test.json", json.dumps(rows).encode(), "application/json")}
    )
    assert upload.status_code == 201, upload.text
    d = upload.json()
    base = root + "/" + d["dataset_id"]
    eda = c.get(base + "/eda?column=x&x=x&y=y")
    assert eda.status_code == 200, eda.text
    info = eda.json()
    assert info["statistics"]["numeric_count"] == 9
    assert info["statistics"]["mean"] == pytest.approx(43 / 9)
    assert sum(b["count"] for b in info["histogram"]) == 9
    assert len(info["scatter"]) == 9
    assert next(x for x in info["columns"] if x["column"] == "x")["missing"] == 1
    geo = c.get(base + "/geography").json()
    assert geo["located"] == 10 and geo["unlocated"] == 0 and geo["points"][0]["positive"] == 7
    body = {
        "revision_id": d["revision_id"],
        "steps": [
            {"operation": "fill_missing", "column": "x", "value": 2},
            {"operation": "calculate", "column": "z", "value": "x + y"},
        ],
    }
    preview = c.post(base + "/prepare/preview", json=body)
    assert preview.status_code == 200 and preview.json()["persisted"] is False
    assert len(c.get(base + "/revisions").json()) == 1
    applied = c.post(base + "/prepare/apply", json=body)
    assert applied.status_code == 201, applied.text
    assert c.get(base + "/records?revision_id=" + d["revision_id"]).json()["items"][2]["data"]["x"] is None
    assert len(c.get(base + "/lineage").json()["revisions"]) == 2
    assert (
        c.get(base + "/records?filter_column=group&filter_value=a&sort=y&descending=true").json()["total"]
        == 5
    )
    for path in ["/eda", "/geography", "/lineage", "/download"]:
        assert clients["outsider"].get(base + path).status_code == 404
    assert clients["viewer"].post(base + "/prepare/apply", json=body).status_code == 403
    assert clients["viewer"].put(base, json={"name": "denied"}).status_code == 403
    assert c.put(base, json={"name": "Renamed"}).status_code == 200
    assert c.post(base + "/duplicate", json={"name": "Copy"}).status_code == 201
    for fmt in ["csv", "json", "xlsx"]:
        response = c.get(base + "/download?format=" + fmt)
        assert response.status_code == 200 and len(response.content) > 0
    assert c.delete(base + "?confirm_name=wrong").status_code == 422
    assert c.delete(base + "?confirm_name=Renamed").status_code == 200
    assert c.get(base + "/records").status_code == 404
    assert len(c.get(root).json()) == 1


def test_xlsx_typed_import_and_formula_safe_export(context, workspace):
    from openpyxl import Workbook, load_workbook

    _, clients, _, _, _ = context
    c = clients["owner"]
    p = c.post("/v1/projects", json={"workspace_id": workspace, "name": "TEST_ONLY Excel"}).json()["id"]
    root = f"/v1/projects/{p}/datasets"
    book = Workbook()
    sheet = book.active
    sheet.append(["id", "x", "formula"])
    sheet.append(["001", 5, "=1+1"])
    out = io.BytesIO()
    book.save(out)
    book.close()
    response = c.post(root + "/import", files={"file": ("sample.xlsx", out.getvalue())})
    assert response.status_code == 201, response.text
    base = root + "/" + response.json()["dataset_id"]
    row = c.get(base + "/records").json()["items"][0]["data"]
    assert row == {"id": "001", "x": 5, "formula": "=1+1"}
    xlsx = c.get(base + "/download?format=xlsx")
    output = load_workbook(io.BytesIO(xlsx.content), read_only=True, data_only=False)
    headers, exported = list(output.active.values)
    assert dict(zip(headers, exported))["formula"] == "'=1+1"
    output.close()
