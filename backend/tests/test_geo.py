from app.geo import haversine_km


def test_same_point_is_zero():
    assert haversine_km(12.85, 74.84, 12.85, 74.84) == 0


def test_short_hop_inside_a_ward():
    # Lakshmi's house to the real volunteer's base: about half a kilometre
    assert 0.4 < haversine_km(12.8530, 74.8370, 12.8562, 74.8398) < 0.55


def test_long_distance():
    # Mangaluru to Bengaluru is roughly 300 km in a straight line
    assert 290 < haversine_km(12.87, 74.84, 12.97, 77.59) < 315


def test_symmetric():
    a = haversine_km(12.80, 74.84, 12.92, 74.83)
    assert abs(a - haversine_km(12.92, 74.83, 12.80, 74.84)) < 1e-9
