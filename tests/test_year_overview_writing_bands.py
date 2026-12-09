from app.dashboards.routes import _band_short


def test_writing_bands_map_to_overview_bands():
    # Writing results are stored as working_towards / expected / greater_depth.
    assert _band_short('working_towards') == 'WT'
    assert _band_short('expected') == 'ARE'
    assert _band_short('greater_depth') == 'EXS'
