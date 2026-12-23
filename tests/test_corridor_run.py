"""The corridor pilot's lazy tile mosaic gives the unchanged exact line kernel the same answer as a dense grid."""

import numpy as np
from affine import Affine

import corridor_pilot as CP
import corridor_run as CR
import solid_column as S


def test_mosaic_matches_dense_grid():
    rng = np.random.default_rng(3)
    n = CR.N
    x0, y1 = CP.X_LAT, CP.Y_LAT + 2 * CP.TILE            # 2 x 3 tiles
    dense = (850 + rng.uniform(0, 40, (2 * n, 3 * n))).astype(np.float32)
    dense[100:110, 2000:2010] = 990                       # a tall block
    dense[2 * n - 5:, :5] = np.nan                        # no data in one corner
    tiles = {}
    for i in range(2):
        for j in range(3):
            name = CP.tile_of(x0 + j * CP.TILE + 1, y1 - (i + 1) * CP.TILE + 1)[0]
            tiles[name] = dense[i * n:(i + 1) * n, j * n:(j + 1) * n]
    m = CR.Mosaic(tiles.get, x0, y1, dense.shape, cache=2)
    tr = Affine(1.5, 0, x0, 0, -1.5, y1)
    r, c = rng.integers(0, 2 * n, 500), rng.integers(0, 3 * n, 500)
    assert np.array_equal(m[r, c], dense[r, c], equal_nan=True)
    for ox, oy, tx, ty in [(x0 + 10, y1 - 10, x0 + 6700, y1 - 4400), (x0 + 6000, y1 - 300, x0 + 50, y1 - 4000),
                           (x0 + 3001, y1 - 160, x0 + 2990, y1 - 150)]:
        a = S.exact_line(dense, dense, tr, tx, ty, 1100.0, ox, oy, 5.25, 0.857)
        b = S.exact_line(m, m, tr, tx, ty, 1100.0, ox, oy, 5.25, 0.857)
        assert a["blocked"] == b["blocked"] and a["need_ft"] == b["need_ft"]
        assert np.array_equal(a["depth"], b["depth"], equal_nan=True)


def test_open_cell_moves_out_of_a_building():
    dem = np.full((100, 100), 850.0, np.float32)
    hi = dem.copy()
    hi[40:60, 40:60] = 900                              # a building
    rc, d = CR.open_cell((50, 50), dem, hi, 5.25)
    assert d == 15.0 and hi[rc] - dem[rc] <= 5.25
    assert CR.open_cell((10, 10), dem, hi, 5.25) == ((10, 10), 0.0)


def test_strip_cells_are_lattice_block_corners_within_the_strip():
    import corridor_strip as ST
    ax = (821168.98, 482832.6)
    t = np.linspace(0, 1, 400)
    P = np.column_stack([ax[0] + 3000 + 2000 * t, ax[1] + 3000 + 1500 * t])
    dist = np.hypot(P[:, 0] - ax[0], P[:, 1] - ax[1])
    R, C, x, y, along = ST.strip_cells(P, dist, 4500.0, 5500.0, 50.0)
    assert R.size > 1000 and (R % 4 == 0).all() and (C % 4 == 0).all()
    d = np.min(np.hypot(x[:, None] - P[None, :, 0], y[:, None] - P[None, :, 1]), axis=1)
    assert (d <= 50).all() and ((along >= 4500) & (along < 5500)).all()
