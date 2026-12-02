import json
import uuid
from datetime import timedelta

import httpx
import pytest

from app.config import Settings
from app.models.inventory_scan import InventoryScan
from app.services.kitchen_ai import KitchenScanResult, ScanError, ScannedItem
from app.services.kroger import KrogerClient, KrogerPrice, _best_price, size_grams
from app.services.photo_storage import StorageError, SupabasePhotoStorage
from app.services.plan_generation import PlanGenerator, run_plan_job
from app.services.scan import STALE_SCAN, clean_items, expire_stale_scans, run_scan_job
from tests.conftest import SUPABASE_URL, make_token
from tests.plan_fakes import FakeDrafter, FakeNutrition
from tests.test_auth import _mock_supabase, auth
from tests.test_plans import plan_body

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


@pytest.fixture
def token() -> str:
    return make_token(sub=uuid.uuid4())


def item(name: str, **overrides) -> ScannedItem:
    fields = {
        "name": name,
        "quantity": 1.0,
        "unit": None,
        "sure": True,
        "doubt": None,
        "alternatives": None,
        "note": "",
        "photo": 1,
        "price_cents": None,
        "package_count": None,
        "package_grams": None,
        "price_key": None,
        "upc": None,
    }
    return ScannedItem(**(fields | overrides))


class FakeReader:
    def __init__(self, result: KitchenScanResult | Exception | None = None) -> None:
        self.result = result
        self.photos = []
        self.input_tokens = 0
        self.output_tokens = 0

    async def read(self, photos):
        self.photos.append(photos)
        self.input_tokens += 1500
        self.output_tokens += 300
        if isinstance(self.result, Exception):
            raise self.result
        return self.result or KitchenScanResult(
            items=[
                item(
                    "Chicken  breast",
                    quantity=1.5,
                    unit="lb",
                    price_cents=899,
                    package_count=1,
                    package_grams=680,
                ),
                item("Eggs", quantity=12, price_cents=420, package_grams=600),
                item("Spinach", sure=False, note="1 bag, in the crisper drawer", photo=2),
                # Fridge items never carry a price, whatever Claude says.
                item("Salsa", sure=False, photo=2, price_cents=300, package_grams=450),
                item("eggs"),  # duplicate
                item("   "),
            ],
            store_name="Kroger",
        )


def upload(client, token, photos=((JPEG, "receipt"), (PNG, "fridge"))):
    return client.post(
        "/scans",
        files=[("photos", (f"{n}.jpg", data, "image/jpeg")) for n, (data, _) in enumerate(photos)],
        data={"kinds": [kind for _, kind in photos]},
        headers=auth(token),
    )


def run_scan_jobs(client, reader: FakeReader | None = None) -> None:
    reader = reader or FakeReader()
    while client.plan_queue.scan_ids:
        scan_id = client.plan_queue.scan_ids.pop(0)
        client.portal.call(
            run_scan_job,
            client.sessionmaker,
            scan_id,
            lambda: reader,
            lambda: client.photo_storage,
            Settings(),
        )


def scan(client, token, reader=None) -> dict:
    resp = upload(client, token)
    assert resp.status_code == 202, resp.text
    run_scan_jobs(client, reader)
    return client.get(f"/scans/{resp.json()['id']}", headers=auth(token)).json()


def test_upload_stores_photos_and_queues_a_pending_scan(client, token):
    resp = upload(client, token)
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["status"] == "pending"
    assert [p["kind"] for p in body["photos"]] == ["receipt", "fridge"]
    assert "path" not in body["photos"][0]
    assert client.plan_queue.scan_ids == [uuid.UUID(body["id"])]
    paths = sorted(client.photo_storage.files)
    assert paths[0].endswith(f"/{body['id']}/1.jpg")
    assert paths[1].endswith(f"/{body['id']}/2.png")


def test_the_job_reads_items_with_receipt_prices_only(client, token):
    reader = FakeReader()
    body = scan(client, token, reader)
    assert body["status"] == "ready"
    assert body["store_name"] == "Kroger"
    assert [i["name"] for i in body["items"]] == ["Chicken breast", "Eggs", "Spinach", "Salsa"]
    chicken, eggs, spinach, salsa = body["items"]
    assert eggs["price_cents"] == 420
    assert chicken["source"] == "receipt" and chicken["price_cents"] == 899
    assert chicken["quantity"] == 1.5 and chicken["unit"] == "lb"
    assert spinach == {
        "name": "Spinach",
        "quantity": 1.0,
        "unit": None,
        "sure": False,
        "doubt": "presence",
        "alternatives": None,
        "note": "1 bag, in the crisper drawer",
        "source": "fridge",
        "price_cents": None,
    }
    assert salsa["price_cents"] is None
    # Claude saw the photos in order, with their kinds.
    photos = reader.photos[0]
    assert [(p.kind, p.content_type) for p in photos] == [
        ("receipt", "image/jpeg"),
        ("fridge", "image/png"),
    ]

    async def tokens():
        async with client.sessionmaker() as session:
            row = await session.get(InventoryScan, uuid.UUID(body["id"]))
            return row.claude_input_tokens, row.claude_output_tokens

    assert client.portal.call(tokens) == (1500, 300)


def test_a_failed_read_says_why(client, token):
    body = scan(client, token, FakeReader(ScanError("Couldn't read these photos.")))
    assert body["status"] == "failed"
    assert body["error"] == "Couldn't read these photos."
    assert body["items"] == []


def test_a_crash_fails_the_scan_with_a_generic_message(client, token):
    body = scan(client, token, FakeReader(RuntimeError("boom")))
    assert body["status"] == "failed"
    assert "Something went wrong" in body["error"]


def test_missing_anthropic_key_fails_the_scan(client, token):
    from app.services.plan_jobs import build_kitchen_reader

    resp = upload(client, token)
    scan_id = client.plan_queue.scan_ids.pop()
    client.portal.call(
        run_scan_job,
        client.sessionmaker,
        scan_id,
        lambda: build_kitchen_reader(Settings(anthropic_api_key="")),
        lambda: client.photo_storage,
        Settings(),
    )
    body = client.get(f"/scans/{resp.json()['id']}", headers=auth(token)).json()
    assert body["status"] == "failed"
    assert "isn't set up" in body["error"]


@pytest.mark.parametrize(
    "photos, message",
    [
        ([(b"not an image", "receipt")], "isn't a JPEG"),
        ([(JPEG, "fridge")] * 6, "1 to 5 photos"),
        ([(JPEG + b"\x00" * (5 * 1024 * 1024), "receipt")], "too large"),
    ],
)
def test_bad_photos_are_rejected(client, token, photos, message):
    resp = upload(client, token, photos)
    assert resp.status_code == 422
    assert message in resp.json()["detail"]
    assert client.photo_storage.files == {}


def test_each_photo_needs_a_kind(client, token):
    resp = client.post(
        "/scans",
        files=[
            ("photos", ("a.jpg", JPEG, "image/jpeg")),
            ("photos", ("b.jpg", JPEG, "image/jpeg")),
        ],
        data={"kinds": ["receipt"]},
        headers=auth(token),
    )
    assert resp.status_code == 422
    resp = upload(client, token, [(JPEG, "freezer")])
    assert resp.status_code == 422


def test_an_upload_outage_is_a_502(client, token):
    client.photo_storage.fail_uploads = True
    resp = upload(client, token)
    assert resp.status_code == 502
    assert client.plan_queue.scan_ids == []


def test_scans_are_private(client, token):
    body = scan(client, token)
    other = make_token(sub=uuid.uuid4())
    assert client.get(f"/scans/{body['id']}", headers=auth(other)).status_code == 404
    assert client.post("/scans", files=[], headers={}).status_code == 401


def run_plan_jobs(client, generator: PlanGenerator) -> None:
    while client.plan_queue.plan_ids:
        plan_id = client.plan_queue.plan_ids.pop(0)
        client.portal.call(run_plan_job, client.sessionmaker, plan_id, lambda: generator)


def test_a_plan_uses_the_receipt_price(client, token):
    body = scan(client, token)
    resp = client.post(
        "/plans",
        json=plan_body(inventory=[{"name": "Chicken breast", "quantity": 1.5, "unit": "lb"}])
        | {"scan_ids": [body["id"]]},
        headers=auth(token),
    )
    assert resp.status_code == 202, resp.text
    run_plan_jobs(client, PlanGenerator(FakeDrafter(), FakeNutrition(), Settings()))
    plan = client.get(f"/plans/{resp.json()['id']}", headers=auth(token)).json()
    assert plan["status"] == "ready", plan["error"]
    chicken = [g for g in plan["grocery_items"] if g["name"] == "Chicken breast"]
    bought = [g for g in chicken if not g["in_kitchen"]]
    assert bought and bought[0]["price_source"] == "receipt"
    # $8.99 per 680 g package, whole packages.
    assert bought[0]["price_cents"] % 899 == 0
    rice = next(g for g in plan["grocery_items"] if g["name"] == "White rice")
    assert rice["price_source"] == "bls"


def test_a_plan_rejects_someone_elses_or_unfinished_scan(client, token):
    other = make_token(sub=uuid.uuid4())
    theirs = scan(client, other)
    resp = client.post("/plans", json=plan_body(scan_ids=[theirs["id"]]), headers=auth(token))
    assert resp.status_code == 422
    pending = upload(client, token).json()
    resp = client.post("/plans", json=plan_body(scan_ids=[pending["id"]]), headers=auth(token))
    assert resp.status_code == 422
    assert client.plan_queue.plan_ids == []


class FakeKroger:
    def __init__(self, prices: dict[str, KrogerPrice | None]) -> None:
        self.prices = prices
        self.calls: list[tuple[str, str]] = []

    async def price(self, location_id: str, name: str):
        self.calls.append((location_id, name))
        return self.prices.get(name)


def test_a_kroger_store_uses_kroger_prices_below_receipts(client, token):
    body = scan(client, token)
    kroger = FakeKroger(
        {
            "white rice": KrogerPrice(grams=907, price_cents=199, label="32 oz", description="x"),
            # The receipt price wins over Kroger's.
            "chicken breast": KrogerPrice(grams=454, price_cents=1, label="1 lb", description="x"),
        }
    )
    resp = client.post(
        "/plans",
        json=plan_body(
            store={"name": "Kroger, Main St", "kroger_location_id": "01400943"},
            scan_ids=[body["id"]],
        ),
        headers=auth(token),
    )
    run_plan_jobs(client, PlanGenerator(FakeDrafter(), FakeNutrition(), Settings(), kroger=kroger))
    plan = client.get(f"/plans/{resp.json()['id']}", headers=auth(token)).json()
    assert plan["status"] == "ready", plan["error"]
    sources = {g["name"]: g["price_source"] for g in plan["grocery_items"] if not g["in_kitchen"]}
    assert sources["White rice"] == "kroger"
    assert sources["Chicken breast"] == "receipt"
    assert sources["Broccoli"] == "estimate"  # Kroger had no match
    assert {loc for loc, _ in kroger.calls} == {"01400943"}
    # Olive oil is a staple assumed on hand, so it's never looked up.
    assert "olive oil" not in {name for _, name in kroger.calls}
    assert "chicken breast" not in {name for _, name in kroger.calls}


def test_no_kroger_lookups_without_a_location(client, token):
    kroger = FakeKroger({})
    client.post("/plans", json=plan_body(), headers=auth(token))
    run_plan_jobs(client, PlanGenerator(FakeDrafter(), FakeNutrition(), Settings(), kroger=kroger))
    assert kroger.calls == []


@pytest.mark.parametrize(
    "size, grams",
    [
        ("16 oz", 454),
        ("1 lb", 454),
        ("2 lbs", 907),
        ("64 fl oz", 1893),
        ("1 gal", 3785),
        ("500 g", 500),
        ("1.5 kg", 1500),
        ("6 ct / 5.3 oz", 902),
        ("12 ct", None),
        ("1/2 gal", 1893),
        ("1 1/2 lb", 680),
        ("3/4 lb", 340),
        ("1/0 lb", None),
        ("each", None),
        ("", None),
    ],
)
def test_size_grams(size, grams):
    assert size_grams(size) == grams


def test_best_price_needs_every_word_and_a_size():
    products = [
        {
            "description": "Rice Krispies Cereal",
            "items": [{"size": "12 oz", "price": {"regular": 4.99}}],
        },
        {
            "description": "Kroger Long Grain White Rice",
            "items": [{"size": "each", "price": {"regular": 1}}],
        },
        {
            "description": "Kroger® Long Grain Enriched White Rice",
            "items": [{"size": "32 oz", "price": {"regular": 2.49, "promo": 1.99}}],
        },
    ]
    found = _best_price("white rice", products)
    assert found == KrogerPrice(
        grams=907,
        price_cents=249,
        label="32 oz",
        description="Kroger® Long Grain Enriched White Rice",
    )
    assert _best_price("basmati rice", products) is None


def test_kroger_client_gets_a_token_and_caches_prices():
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path == "/v1/connect/oauth2/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 1800})
        if request.url.path == "/v1/locations":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "locationId": "01400943",
                            "chain": "KROGER",
                            "name": "Kroger - Main St",
                            "address": {
                                "addressLine1": "1 Main St",
                                "city": "Cincinnati",
                                "state": "OH",
                            },
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "description": "Large Eggs",
                        "items": [{"size": "24 oz", "price": {"regular": 3.5}}],
                    }
                ]
            },
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            kroger = KrogerClient("id", "secret", http=http)
            stores = await kroger.stores_near("45202")
            first = await kroger.price("01400943", "eggs")
            second = await kroger.price("01400943", "Eggs")
            return stores, first, second

    import anyio

    stores, first, second = anyio.run(run)
    assert stores[0].location_id == "01400943"
    assert stores[0].address == "1 Main St, Cincinnati, OH"
    assert first == second and first.price_cents == 350 and first.grams == 680
    paths = [c.url.path for c in calls]
    assert paths.count("/v1/connect/oauth2/token") == 1
    assert paths.count("/v1/products") == 1
    product_call = next(c for c in calls if c.url.path == "/v1/products")
    assert product_call.url.params["filter.locationId"] == "01400943"
    assert product_call.headers["Authorization"] == "Bearer tok"


def test_kroger_stores_endpoint(client, token):
    from app.api.deps import get_kroger
    from app.main import app
    from app.services.kroger import KrogerStore

    # Not set up, whatever credentials this machine's environment has.
    app.dependency_overrides[get_kroger] = lambda: None
    assert client.get("/stores/kroger?zip=45202", headers=auth(token)).status_code == 503

    class Stores:
        async def stores_near(self, zip_code):
            return [KrogerStore("01400943", "Kroger - Main St", "KROGER", "1 Main St")]

    app.dependency_overrides[get_kroger] = lambda: Stores()
    resp = client.get("/stores/kroger?zip=45202", headers=auth(token))
    assert resp.json() == {
        "stores": [
            {
                "location_id": "01400943",
                "name": "Kroger - Main St",
                "chain": "KROGER",
                "address": "1 Main St",
            }
        ]
    }
    assert client.get("/stores/kroger?zip=4520", headers=auth(token)).status_code == 422


def test_supabase_storage_creates_the_bucket_on_first_upload():
    calls: list[httpx.Request] = []
    uploads = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal uploads
        calls.append(request)
        if request.url.path.startswith("/storage/v1/object/"):
            uploads += 1
            if uploads == 1:
                return httpx.Response(400, json={"statusCode": "404", "error": "Bucket not found"})
        return httpx.Response(200, json={})

    settings = Settings(supabase_url=SUPABASE_URL, supabase_secret_key="sb_secret_test")
    storage = SupabasePhotoStorage(settings, transport=httpx.MockTransport(handler))
    import anyio

    anyio.run(storage.upload, "u/s/1.jpg", JPEG, "image/jpeg")
    assert [(c.method, c.url.path) for c in calls] == [
        ("POST", "/storage/v1/object/kitchen-photos/u/s/1.jpg"),
        ("POST", "/storage/v1/bucket"),
        ("POST", "/storage/v1/object/kitchen-photos/u/s/1.jpg"),
    ]
    assert json.loads(calls[1].content)["public"] is False
    assert all(c.headers["apikey"] == "sb_secret_test" for c in calls)
    assert all("Authorization" not in c.headers for c in calls)


def test_deleting_the_account_deletes_its_photos(client, monkeypatch):
    user_id = uuid.uuid4()
    token = make_token(sub=user_id)
    scan(client, token)
    calls = _mock_supabase(monkeypatch, 200)
    assert client.delete("/me", headers=auth(token)).status_code == 204
    storage_call = next(c for c in calls if "/storage/" in c.url.path)
    assert storage_call.method == "DELETE"
    prefixes = json.loads(storage_call.content)["prefixes"]
    assert len(prefixes) == 2 and all(p.startswith(f"{user_id}/") for p in prefixes)


def test_deleting_the_account_keeps_everything_if_photos_cant_be_deleted(client, monkeypatch):
    user_id = uuid.uuid4()
    token = make_token(sub=user_id)
    scan(client, token)
    calls = _mock_supabase(monkeypatch, 500)
    assert client.delete("/me", headers=auth(token)).status_code == 502
    # Storage failed first, so the account and its scans are still there to retry with.
    assert not any("/auth/" in c.url.path for c in calls)
    assert len(client.get("/me", headers=auth(token)).json()["id"]) > 0

    async def scans():
        async with client.sessionmaker() as session:
            rows = await session.execute(
                __import__("sqlalchemy").select(InventoryScan).filter_by(user_id=user_id)
            )
            return len(list(rows.scalars()))

    assert client.portal.call(scans) == 1


@pytest.mark.parametrize(
    "token_body, product_body",
    [
        ([], None),
        ({"access_token": "tok", "expires_in": None}, {"data": "nope"}),
        (
            {"access_token": "tok"},
            {
                "data": [
                    {
                        "description": "Eggs",
                        "address": 5,
                        "items": [{"size": "12 oz", "price": {"regular": "x"}}],
                    }
                ]
            },
        ),
    ],
)
def test_malformed_kroger_responses_are_kroger_errors(token_body, product_body):
    from app.services.kroger import KrogerError

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/connect/oauth2/token":
            return httpx.Response(200, json=token_body)
        return httpx.Response(200, json=product_body)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            kroger = KrogerClient("id", "secret", http=http)
            with pytest.raises(KrogerError):
                await kroger.price("01400943", "eggs")
            with pytest.raises(KrogerError):
                await kroger.stores_near("45202")

    import anyio

    anyio.run(run)


def test_too_many_photos_are_rejected_before_reading(client, token, monkeypatch):
    from starlette.datastructures import UploadFile

    reads = 0
    real_read = UploadFile.read

    async def counting_read(self, size=-1):
        nonlocal reads
        reads += 1
        return await real_read(self, size)

    monkeypatch.setattr(UploadFile, "read", counting_read)
    resp = upload(client, token, [(JPEG, "fridge")] * 6)
    assert resp.status_code == 422
    assert reads == 0


def test_a_second_run_of_a_scan_job_changes_nothing(client, token):
    from sqlalchemy import func, select

    from app.models.receipt_price import SavedReceiptPrice

    resp = upload(client, token)
    scan_id = uuid.UUID(resp.json()["id"])
    # The same job delivered twice, the second while the first is still reading.
    client.plan_queue.scan_ids.append(scan_id)
    run_scan_jobs(client)

    async def count():
        async with client.sessionmaker() as session:
            return await session.scalar(select(func.count()).select_from(SavedReceiptPrice))

    assert client.portal.call(count) == 2


FRIDGE = [{"kind": "fridge", "path": "a.jpg"}]


def questions(*items: ScannedItem) -> list[tuple]:
    cleaned = clean_items(KitchenScanResult(items=list(items), store_name=None), FRIDGE)
    return [(i["name"], i["sure"], i["doubt"], i["alternatives"]) for i in cleaned]


def test_unsure_items_get_one_of_three_questions():
    assert questions(
        item("rice", sure=False, doubt="amount"),
        item("eggs", sure=False, doubt="presence"),
        item("marinara", sure=False, doubt="identity", alternatives=["marinara", "salsa"]),
        item("butter", sure=False),
        item("milk", doubt="amount"),
    ) == [
        ("rice", False, "amount", None),
        ("eggs", False, "presence", None),
        ("marinara", False, "identity", ["marinara", "salsa"]),
        ("butter", False, "presence", None),
        ("milk", True, None, None),
    ]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("salsa or marinara?", ["salsa", "marinara"]),
        ("Salsa (or marinara)", ["Salsa", "marinara"]),
        ("salsa, pesto, or marinara", ["salsa", "pesto", "marinara"]),
        ("salsa, pesto, marinara or ketchup", ["salsa", "pesto", "marinara"]),
    ],
)
def test_a_choice_in_the_name_becomes_options(name, expected):
    # Even when Claude marks it sure, a name that is a choice has to be asked.
    assert questions(item(name)) == [(expected[0], False, "identity", expected)]


@pytest.mark.parametrize(
    "name",
    [
        "milk, 2%",
        "1/2 gallon milk",
        "chicken w/ rice",
        "oregano",
        "tomato/basil sauce",
        # A slash on a sure item is part of the name: one flavor, not a choice.
        "tomato/basil",
    ],
)
def test_ordinary_names_are_not_split(name):
    assert questions(item(name)) == [(name, True, None, None)]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("salsa/marinara", ["salsa", "marinara"]),
        ("salsa / marinara / pesto", ["salsa", "marinara", "pesto"]),
    ],
)
def test_a_slash_on_an_unsure_item_becomes_options(name, expected):
    assert questions(item(name, sure=False)) == [(expected[0], False, "identity", expected)]


@pytest.mark.parametrize(
    "name", ["salsa, pesto or marinara", "milk, 2% or whole", "chicken thighs, bone-in or boneless"]
)
def test_a_choice_that_could_be_read_two_ways_is_asked_as_written(name):
    # A list or one food's qualifier: rather than guess the options, ask Have it / Don't.
    assert questions(item(name + "?")) == [(name, False, "presence", None)]


def test_identity_options_are_tidied():
    assert questions(
        # The name joins the options, repeats go, and A2 shows at most three.
        item("salsa", sure=False, doubt="identity", alternatives=["Salsa", " pico ", "dip", "x"]),
        # One option is no choice, so it asks whether they have it.
        item("pesto", sure=False, doubt="identity", alternatives=["pesto"]),
        item("hummus", sure=False, doubt="identity", alternatives=None),
        # Options without a doubt still make it a choice.
        item("rice", sure=False, alternatives=["quinoa"]),
        item("bread?", sure=False, doubt="presence"),
    ) == [
        ("salsa", False, "identity", ["salsa", "pico", "dip"]),
        ("pesto", False, "presence", None),
        ("hummus", False, "presence", None),
        ("rice", False, "identity", ["rice", "quinoa"]),
        ("bread", False, "presence", None),
    ]


@pytest.mark.parametrize("reader", [FakeReader(), FakeReader(ScanError("Couldn't read these."))])
def test_photos_are_deleted_once_the_read_finishes(client, token, reader):
    body = scan(client, token, reader)
    assert body["status"] in ("ready", "failed")
    assert client.photo_storage.files == {}

    async def paths():
        async with client.sessionmaker() as session:
            row = await session.get(InventoryScan, uuid.UUID(body["id"]))
            return [p["path"] for p in row.photos]

    # Still listed, so deleting the account covers them if this delete had failed.
    assert len(client.portal.call(paths)) == 2


def test_a_failed_photo_delete_keeps_the_read(client, token, monkeypatch):
    async def fail(paths):
        raise StorageError("down")

    monkeypatch.setattr(client.photo_storage, "delete", fail)
    body = scan(client, token)
    assert body["status"] == "ready" and body["items"]
    assert len(client.photo_storage.files) == 2


def test_stale_pending_scans_fail_and_lose_their_photos(client, token):
    stale = upload(client, token).json()["id"]
    fresh = upload(client, token).json()["id"]
    client.plan_queue.scan_ids.clear()  # Both jobs were lost.

    async def age_and_expire():
        async with client.sessionmaker() as session:
            row = await session.get(InventoryScan, uuid.UUID(stale))
            row.created_at -= STALE_SCAN + timedelta(minutes=1)
            await session.commit()
        async with client.sessionmaker() as session:
            return await expire_stale_scans(session, client.photo_storage)

    assert client.portal.call(age_and_expire) == 1
    expired = client.get(f"/scans/{stale}", headers=auth(token)).json()
    assert expired["status"] == "failed" and "too long" in expired["error"]
    assert client.get(f"/scans/{fresh}", headers=auth(token)).json()["status"] == "pending"
    assert all(f"/{fresh}/" in path for path in client.photo_storage.files)
    assert len(client.photo_storage.files) == 2
