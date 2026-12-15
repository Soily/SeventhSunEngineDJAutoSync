from engine_dj_auto_sync.navigation import TreeModel, Row, Frame


def test_visible_target_descendants_indicate_upward_navigation():
    catalog = [
        (1, "Music Library", 0),
        (2, "Imported Music", 1),
        (3, "Artist A", 2),
        (4, "Artist B", 2),
        (5, "Artist C", 2),
    ]

    parent = {"id": 1, "name": "Music Library", "unique": True}
    child = {
        "id": 2,
        "name": "Imported Music",
        "unique": True,
        "catalog": catalog,
    }

    model = TreeModel([parent, child])

    frame = Frame(
        rows=(
            Row("Artist A", 60, 30, (100, 30)),
            Row("Artist B", 60, 60, (100, 60)),
            Row("Artist C", 60, 90, (100, 90)),
        ),
        profile=(),
        region=(0, 0, 845, 400),
    )

    assert model.distance_hint(frame, parent, child) == -1
